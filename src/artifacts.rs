//! After authorization, serve the immutable bytes the model actually wrote.
use crate::{
    api::{BUSY, Error, MISSING, Reply, User},
    *,
};
use axum::{
    Extension, Json,
    body::Body,
    extract::{Path, Query, State},
    http::{StatusCode, header},
    response::{IntoResponse, Response},
};
use tokio::io::AsyncReadExt;
use tokio_util::io::ReaderStream;

pub fn valid_path(name: &str) -> bool {
    name.len() <= 512
        && name.split('/').all(|s| {
            !s.is_empty()
                && !s.starts_with('.')
                && s.bytes()
                    .all(|c| c.is_ascii_alphanumeric() || matches!(c, b'_' | b'-' | b'.'))
        })
}

pub async fn snapshot(
    State(app): State<Shared>,
    Extension(User(owner)): Extension<User>,
    Path(id): Path<i64>,
) -> Reply<Json<Value>> {
    let files: Value = sqlx::query_scalar(
        "SELECT files FROM runs WHERE id=$1 AND owner=$2 AND prefix IS NOT NULL",
    )
    .bind(id)
    .bind(owner)
    .fetch_optional(&app.db)
    .await?
    .ok_or(MISSING)?;
    Ok(Json(json!({"id":id,"files":files})))
}

pub async fn analysis(
    a: State<Shared>,
    user: Extension<User>,
    Path((id, name)): Path<(i64, String)>,
) -> Reply<Response> {
    if !safe_id(&name) {
        return Err(MISSING);
    }
    file(a, user, Path((id, format!("analysis/{name}")))).await
}

pub async fn file(
    State(app): State<Shared>,
    Extension(User(owner)): Extension<User>,
    Path((id, name)): Path<(i64, String)>,
) -> Reply<Response> {
    if !valid_path(&name) {
        return Err(MISSING);
    }
    let permit = app
        .downloads
        .clone()
        .try_acquire_owned()
        .map_err(|_| BUSY)?;
    // Ownership and published files never change. Include the authenticated principal
    // in the key, and admit entries only after the owner-scoped manifest query.
    let key = (owner, id, name.clone());
    let (size, body) = if let Some(bytes) = app.blobs.get(&key).await {
        (bytes.len() as i64, Body::from(bytes))
    } else {
        let (prefix,size):(String,i64)=sqlx::query_as("SELECT prefix,(files->>$3::text)::bigint FROM runs WHERE id=$1 AND owner=$2 AND prefix IS NOT NULL AND files ? $3")
        .bind(id).bind(&key.0).bind(&name).fetch_optional(&app.db).await?.ok_or(MISSING)?;
        let relative = format!("{prefix}/{name}");
        let path = app.root.join(&relative);
        let body = if size <= (2 << 20) {
            let data = app
                .blobs
                .try_get_with(key, async {
                    let mut data = Vec::with_capacity(size as usize);
                    fs::File::open(&path)
                        .await?
                        .take(size as u64 + 1)
                        .read_to_end(&mut data)
                        .await?;
                    if data.len() != size as usize {
                        return Err(std::io::Error::other("artifact size changed"));
                    }
                    Ok::<_, std::io::Error>(Bytes::from(data))
                })
                .await
                .map_err(|_| Error(StatusCode::SERVICE_UNAVAILABLE, "Unable to read artifact"))?;
            Body::from(data)
        } else {
            let file = fs::File::open(path).await?;
            if file.metadata().await?.len() != size as u64 {
                return Err(Error(
                    StatusCode::SERVICE_UNAVAILABLE,
                    "Artifact size changed",
                ));
            }
            let stream = ReaderStream::with_capacity(file.take(size as u64), 128 << 10);
            use futures_util::StreamExt;
            Body::from_stream(stream.map(move |item| {
                let _keep = &permit;
                item
            }))
        };
        (size, body)
    };
    let kind = if name.starts_with("analysis/") {
        "application/vnd.apache.arrow.stream"
    } else if name.ends_with(".json") {
        "application/json"
    } else {
        "application/octet-stream"
    };
    Ok((
        [
            (header::CONTENT_TYPE, kind.to_owned()),
            (header::CONTENT_LENGTH, size.to_string()),
            (header::X_CONTENT_TYPE_OPTIONS, "nosniff".into()),
        ],
        body,
    )
        .into_response())
}

#[derive(Deserialize)]
pub struct Cursor {
    cursor: Option<usize>,
    limit: Option<usize>,
}
pub async fn logs(
    State(app): State<Shared>,
    Extension(User(owner)): Extension<User>,
    Path(id): Path<i64>,
    Query(query): Query<Cursor>,
) -> Reply<Response> {
    let key = (owner, id);
    let default_page = query.limit.is_none() && query.cursor.is_none();
    if default_page && let Some(bytes) = app.logs.get(&key).await {
        return Ok(api::encoded(bytes));
    }
    let (attempt, prefix, status, done): (String, Option<String>, String, bool) = sqlx::query_as(
        "SELECT attempt,prefix,status,finished IS NOT NULL FROM runs WHERE id=$1 AND owner=$2",
    )
    .bind(id)
    .bind(&key.0)
    .fetch_optional(&app.db)
    .await?
    .ok_or(MISSING)?;
    let root = app.root.join(&attempt);
    let published = prefix.is_some();
    let path = match prefix {
        Some(prefix) => Some(app.root.join(prefix)),
        None => crate::controller::pod_dirs(&root).await?.into_iter().next(),
    };
    let mut items = vec![];
    let mut truncated = false;
    if let Some(dir) = path {
        match fs::File::open(dir.join("events.ndjson")).await {
            Ok(file) => {
                let mut data = Vec::new();
                file.take(1024 * 1024).read_to_end(&mut data).await?;
                truncated = data.len() == 1024 * 1024;
                for line in data
                    .split_inclusive(|b| *b == b'\n')
                    .filter(|s| s.ends_with(b"\n"))
                {
                    if let Ok(value) = serde_json::from_slice::<Value>(line) {
                        items.push(value)
                    }
                }
            }
            Err(e) if e.kind() == std::io::ErrorKind::NotFound => (),
            Err(e) => return Err(e.into()),
        }
    }
    let limit = query.limit.unwrap_or(100).clamp(1, 200);
    let from = query
        .cursor
        .unwrap_or_else(|| items.len().saturating_sub(limit))
        .min(items.len());
    let end = (from + limit).min(items.len());
    let data = Bytes::from(json!({"items":items[from..end],"cursor":end,"more":end<items.len()||!done,"status":status,"attempt":attempt,"truncated":truncated || (done && items.is_empty())}).to_string());
    if default_page && done && published && !items.is_empty() {
        app.logs.insert(key, data.clone()).await;
    }
    Ok(api::encoded(data))
}

#[cfg(test)]
mod tests {
    #[test]
    fn logical_paths() {
        for p in ["/etc", "a/b/..", "a//b", "a\\b", "%2e", "./a", "t/\0"] {
            assert!(!super::valid_path(p))
        }
        assert!(super::valid_path("snapshots/01-fb/inputs/bond_1.parquet"));
    }
}
