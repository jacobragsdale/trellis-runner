use crate::*;

#[derive(Clone, Copy, PartialEq, Eq)]
pub enum Operation {
    Run,
    Sweep,
}

impl Operation {
    fn kind(self) -> &'static str {
        match self {
            Self::Run => "run",
            Self::Sweep => "sweep",
        }
    }
}

#[derive(Deserialize)]
#[serde(tag = "mode", rename_all = "snake_case", deny_unknown_fields)]
enum Sweep {
    Grid {
        base_run_id: i64,
        param_name: String,
        values: Vec<Value>,
    },
    Presets {
        base_run_id: i64,
        preset_ids: Vec<String>,
    },
}

impl Sweep {
    fn fields(&self) -> Reply<(i64, &'static str, Option<&str>, usize)> {
        match self {
            Self::Grid {
                base_run_id,
                param_name,
                values,
            } if (2..=15).contains(&values.len()) && param_name.len() <= 128 => {
                Ok((*base_run_id, "grid", Some(param_name), values.len()))
            }
            Self::Presets {
                base_run_id,
                preset_ids,
            } if (1..=15).contains(&preset_ids.len())
                && preset_ids.iter().all(|id| id.len() <= 64) =>
            {
                Ok((*base_run_id, "presets", None, preset_ids.len()))
            }
            _ => Err(INVALID),
        }
    }
}

use axum::{
    Extension, Json,
    body::Body,
    extract::{Path, Query, State},
    http::{HeaderMap, StatusCode, header},
    middleware::Next,
    response::{IntoResponse, Response},
};
use base64::{Engine, engine::general_purpose::STANDARD};
use subtle::ConstantTimeEq;
use tracing::error;

#[derive(Debug)]
pub struct Error(pub StatusCode, pub &'static str);
pub type Reply<T> = std::result::Result<T, Error>;
pub const MISSING: Error = Error(StatusCode::NOT_FOUND, "Resource not found");
pub const INVALID: Error = Error(StatusCode::UNPROCESSABLE_ENTITY, "Invalid request");
pub const BUSY: Error = Error(
    StatusCode::TOO_MANY_REQUESTS,
    "Capacity reached. Retry later.",
);

impl IntoResponse for Error {
    fn into_response(self) -> Response {
        let mut r = (
            self.0,
            Json(json!({"type":"runner-error","title":self.0.canonical_reason().unwrap_or("Error"),"status":self.0.as_u16(),"detail":self.1,"errors":[]})),
        )
            .into_response();
        r.headers_mut().insert(
            header::CONTENT_TYPE,
            header::HeaderValue::from_static("application/problem+json"),
        );
        if self.0 == StatusCode::TOO_MANY_REQUESTS {
            r.headers_mut()
                .insert(header::RETRY_AFTER, "3".parse().unwrap());
        }
        r
    }
}
impl From<sqlx::Error> for Error {
    fn from(e: sqlx::Error) -> Self {
        error!(error=%e,"database");
        Error(StatusCode::SERVICE_UNAVAILABLE, "Run index unavailable")
    }
}
impl From<std::io::Error> for Error {
    fn from(e: std::io::Error) -> Self {
        error!(error=%e,"storage");
        Error(StatusCode::SERVICE_UNAVAILABLE, "Run storage unavailable")
    }
}

#[derive(Clone)]
pub struct User(pub String);
pub async fn auth(
    State(app): State<Shared>,
    mut req: axum::extract::Request,
    next: Next,
) -> Response {
    if req.method() != axum::http::Method::GET
        && req
            .headers()
            .get("sec-fetch-site")
            .is_some_and(|v| v == "cross-site")
    {
        return StatusCode::FORBIDDEN.into_response();
    }
    let h = req
        .headers()
        .get(header::AUTHORIZATION)
        .and_then(|v| v.to_str().ok())
        .unwrap_or("");
    let cred = h
        .strip_prefix("Basic ")
        .and_then(|v| STANDARD.decode(v).ok())
        .and_then(|v| String::from_utf8(v).ok());
    let token = h
        .strip_prefix("Bearer ")
        .or_else(|| cred.as_deref()?.split_once(':').map(|pair| pair.1))
        .unwrap_or("");
    let name = if app.users.is_empty() {
        "demo".to_owned()
    } else if let Some((name, _)) = app
        .users
        .iter()
        .find(|(_, secret)| bool::from(secret.as_bytes().ct_eq(token.as_bytes())))
    {
        name.clone()
    } else {
        return (
            StatusCode::UNAUTHORIZED,
            [(header::WWW_AUTHENTICATE, "Basic realm=\"Trellis\"")],
        )
            .into_response();
    };
    req.extensions_mut().insert(User(name));
    let mut response = next.run(req).await;
    response.headers_mut().insert(
        header::CACHE_CONTROL,
        header::HeaderValue::from_static("private, no-store"),
    );
    response
}

pub fn encoded(b: impl Into<Body>) -> Response {
    ([(header::CONTENT_TYPE, "application/json")], b.into()).into_response()
}

pub async fn health(State(a): State<Shared>) -> Reply<Json<Value>> {
    let (running, queued): (i64, i64) = sqlx::query_as(
        "SELECT count(*) FILTER(WHERE status!='Queued'),count(*) FILTER(WHERE status='Queued')
         FROM runs WHERE status IN ('Running','Queued','Cancelling')",
    )
    .fetch_one(&a.db)
    .await?;
    Ok(Json(
        json!({"status":"ok","trellis_version":a.catalog.trellis_version,"release":a.catalog.version,"model_count":a.catalog.models.len(),"active_jobs":running,"queued_jobs":queued}),
    ))
}

pub async fn models(
    State(a): State<Shared>,
    Extension(User(owner)): Extension<User>,
) -> Reply<Json<Value>> {
    let rows=sqlx::query_as::<_,(String,i64,i64,Value)>(
        "SELECT c.model,c.n,c.done,r.summary::json FROM (
            SELECT model,count(*) n,count(*) FILTER(WHERE status IN ('Completed','Partial')) done,max(id) id
            FROM runs WHERE owner=$1 AND kind='run' GROUP BY model
         ) c JOIN runs r ON r.id=c.id"
    )
        .bind(owner).fetch_all(&a.db).await?;
    Ok(Json(Value::Array(
        a.catalog
            .models
            .iter()
            .map(|(id, m)| {
                let mut item = m.detail["summary"].clone();
                let latest = rows.iter().find(|row| row.0 == *id);
                item["run_count"] = json!(latest.map_or(0, |r| r.1));
                item["completed_run_count"] = json!(latest.map_or(0, |r| r.2));
                item["latest_run"] = json!(latest.map(|r| &r.3));
                item
            })
            .collect(),
    )))
}
pub async fn model(State(a): State<Shared>, Path(key): Path<String>) -> Reply<Response> {
    Ok(encoded(
        a.catalog.models.get(&key).ok_or(MISSING)?.encoded.clone(),
    ))
}
pub async fn pinned(
    State(a): State<Shared>,
    Extension(User(owner)): Extension<User>,
    Path(id): Path<i64>,
) -> Reply<Response> {
    let (version, key): (String, String) =
        sqlx::query_as("SELECT release,model FROM runs WHERE id=$1 AND owner=$2")
            .bind(id)
            .bind(owner)
            .fetch_optional(&a.db)
            .await?
            .ok_or(MISSING)?;
    if version == a.catalog.version {
        return model(State(a), Path(key)).await;
    }
    held(&a, &version, &key).await
}
/// A model's detail as its release describes it, whichever release is live now.
pub async fn held(a: &App, version: &str, key: &str) -> Reply<Response> {
    let held: Option<String> = sqlx::query_scalar(
        "SELECT catalog::json->'models'->$2::text->>'detail' FROM releases WHERE version=$1",
    )
    .bind(version)
    .bind(key)
    .fetch_one(&a.db)
    .await?;
    Ok(encoded(held.ok_or(MISSING)?))
}

#[derive(Deserialize, Default)]
pub struct Page {
    limit: Option<u32>,
    offset: Option<u32>,
    model_id: Option<String>,
    base_run_id: Option<i64>,
    status: Option<String>,
    search: Option<String>,
}
impl Page {
    fn window(&self) -> (i64, i64) {
        (
            self.limit.unwrap_or(50).clamp(1, 500).into(),
            self.offset.unwrap_or_default().into(),
        )
    }
    fn result(&self, total: i64, count: i64, items: impl Serialize) -> Json<Value> {
        let (limit, offset) = self.window();
        Json(
            json!({"limit":limit,"offset":offset,"total_count":total,"filtered_count":count,"items":items}),
        )
    }
}
pub async fn book(
    State(a): State<Shared>,
    Path(key): Path<String>,
    Query(p): Query<Page>,
) -> Reply<Json<Value>> {
    let model = a.catalog.models.get(&key).ok_or(MISSING)?;
    let book = &model.portfolios;
    let filter = p.search.as_deref().unwrap_or("").to_lowercase();
    let found: Vec<_> = book
        .iter()
        .zip(&model.search)
        .filter_map(|(item, search)| search.contains(&filter).then_some(item))
        .collect();
    let (limit, offset) = p.window();
    Ok(p.result(
        book.len() as i64,
        found.len() as i64,
        found
            .into_iter()
            .skip(offset as usize)
            .take(limit as usize)
            .collect::<Vec<_>>(),
    ))
}

pub async fn list(
    Extension(op): Extension<Operation>,
    State(a): State<Shared>,
    Extension(User(owner)): Extension<User>,
    Query(p): Query<Page>,
) -> Reply<Response> {
    let (limit, offset) = p.window();
    let row:(i64,i64,String)=sqlx::query_as("WITH matching AS NOT MATERIALIZED (
        SELECT id,summary FROM runs WHERE owner=$1 AND kind=$7 AND ($8::bigint IS NULL OR base_id=$8) AND ($2::text IS NULL OR model=$2) AND ($3::text IS NULL OR status=$3)
        AND ($4::text IS NULL OR strpos(lower(concat('TS-',lpad(id::text,greatest(4,length(id::text)),'0'),' ',summary::json->>'label')),lower($4))>0))
        SELECT (SELECT count(*) FROM runs WHERE owner=$1 AND kind=$7),(SELECT count(*) FROM matching),coalesce(string_agg(summary,',' ORDER BY id DESC),'')
        FROM (SELECT * FROM matching ORDER BY id DESC LIMIT $5 OFFSET $6) items")
        .bind(owner).bind(&p.model_id).bind(&p.status).bind(&p.search).bind(limit).bind(offset).bind(op.kind()).bind(p.base_run_id).fetch_one(&a.db).await?;
    Ok(encoded(format!(
        r#"{{"limit":{limit},"offset":{offset},"total_count":{},"filtered_count":{},"items":[{}]}}"#,
        row.0, row.1, row.2
    )))
}

pub async fn read(
    Extension(op): Extension<Operation>,
    State(a): State<Shared>,
    Extension(User(owner)): Extension<User>,
    Path(id): Path<i64>,
) -> Reply<Response> {
    let key = (owner, id);
    if op == Operation::Run
        && let Some(value) = a.terminal.get(&key).await
    {
        return Ok(encoded(value));
    }
    let (body, done): (String, bool) = sqlx::query_as(
        "SELECT body,finished IS NOT NULL FROM runs WHERE id=$1 AND owner=$2 AND kind=$3",
    )
    .bind(id)
    .bind(&key.0)
    .bind(op.kind())
    .fetch_optional(&a.db)
    .await?
    .ok_or(MISSING)?;
    let bytes = Bytes::from(body);
    if done && op == Operation::Run {
        a.terminal.insert(key, bytes.clone()).await;
    }
    Ok(encoded(bytes))
}

pub async fn submit(
    Extension(op): Extension<Operation>,
    State(a): State<Shared>,
    Extension(User(owner)): Extension<User>,
    headers: HeaderMap,
    raw: String,
) -> Reply<Response> {
    accept(a, owner, op, headers, raw, None).await
}

// Resolve identity and parameters from the saved point. The client only supplies its index.
pub async fn promote(
    State(a): State<Shared>,
    Extension(User(owner)): Extension<User>,
    Path((sweep, index)): Path<(i64, i32)>,
    headers: HeaderMap,
) -> Reply<Response> {
    if !(0..15).contains(&index) {
        return Err(INVALID);
    }
    let (model, base, params): (String, i64, String) = sqlx::query_as(
        "SELECT model,base_id,(body::json->'points'->$3::int->'params')::text FROM runs
        WHERE kind='sweep' AND owner=$1 AND id=$2 AND status='Completed'
        AND json_typeof(body::json->'points'->$3::int->'params')='object'",
    )
    .bind(&owner)
    .bind(sweep)
    .bind(index)
    .fetch_optional(&a.db)
    .await?
    .ok_or(MISSING)?;
    let request = Request {
        model_id: model,
        preset_id: None,
        as_of_date: None,
        portfolios: None,
        replay_from_run_id: Some(base),
        params: Some(RawValue::from_string(params).map_err(|_| INVALID)?),
        label: Some(format!("Sweep {sweep} point {}", index + 1)),
    };
    accept(
        a,
        owner,
        Operation::Run,
        headers,
        serde_json::to_string(&request).map_err(|_| INVALID)?,
        Some((sweep, index)),
    )
    .await
}

async fn accept(
    a: Shared,
    owner: String,
    op: Operation,
    headers: HeaderMap,
    raw: String,
    promotion: Option<(i64, i32)>,
) -> Reply<Response> {
    let key = headers
        .get("idempotency-key")
        .and_then(|s| s.to_str().ok())
        .filter(|s| {
            !s.is_empty()
                && s.len() <= 128
                && ["diff:", "paper:", "release:", "trial:"]
                    .iter()
                    .all(|taken| !s.starts_with(taken))
        })
        .ok_or(Error(StatusCode::BAD_REQUEST, "Provide an Idempotency-Key"))?;
    let mut tx = a.db.begin().await?;
    sqlx::query("SELECT pg_advisory_xact_lock(4288822)")
        .execute(&mut *tx)
        .await?;
    if let Some((id, old, status, kind, model)) =
        sqlx::query_as::<_, (i64, String, String, String, String)>(
            "SELECT id,request,status,kind,model FROM runs WHERE owner=$1 AND idem=$2",
        )
        .bind(&owner)
        .bind(key)
        .fetch_optional(&mut *tx)
        .await?
    {
        if old != raw || kind != op.kind() {
            return Err(Error(
                StatusCode::CONFLICT,
                "This key was used for a different request",
            ));
        }
        return Ok(receipt(op, id, &model, &status));
    }
    let sweep: Option<Sweep> = if op == Operation::Sweep {
        Some(serde_json::from_str(&raw).map_err(|_| INVALID)?)
    } else {
        None
    };
    let req: Request = if let Some(sweep) = &sweep {
        let (base, ..) = sweep.fields()?;
        let model_id =
            sqlx::query_scalar("SELECT model FROM runs WHERE id=$1 AND owner=$2 AND kind='run'")
                .bind(base)
                .bind(&owner)
                .fetch_optional(&mut *tx)
                .await?
                .ok_or(MISSING)?;
        Request {
            model_id,
            replay_from_run_id: Some(base),
            preset_id: None,
            as_of_date: None,
            portfolios: None,
            label: None,
            params: None,
        }
    } else {
        serde_json::from_str(&raw).map_err(|_| INVALID)?
    };
    let model = a.catalog.models.get(&req.model_id).ok_or(MISSING)?;
    let mut date = model.detail["as_of_date"].clone();
    if req
        .label
        .as_ref()
        .is_some_and(|l| l.trim().is_empty() || l.chars().count() > 120)
        || req
            .preset_id
            .as_ref()
            .is_some_and(|p| p.is_empty() || p.len() > 64)
        || req
            .params
            .as_ref()
            .is_some_and(|p| !p.get().starts_with('{'))
        || req
            .as_of_date
            .is_some_and(|d| json!(d) != date && !model.days.contains(&d))
        || req.portfolios.as_ref().is_some_and(|ids| {
            let mut seen = std::collections::HashSet::new();
            ids.is_empty()
                || ids.len() > 10000
                || ids
                    .iter()
                    .any(|p| !model.permitted.contains(p) || !seen.insert(p))
        })
    {
        return Err(INVALID);
    }
    if let Some(day) = req.as_of_date {
        date = json!(day);
    }
    let base = if let Some(parent) = req.replay_from_run_id {
        if req.portfolios.is_some() {
            return Err(INVALID);
        }
        let (prefix, day) = sqlx::query_as::<_,(String,Value)>(
            "SELECT prefix,body::json->'as_of_date' FROM runs WHERE id=$1 AND owner=$2 AND model=$3 AND kind='run'
             AND prefix IS NOT NULL AND status IN ('Completed','Partial','Rejected') AND release=$4"
        )
            .bind(parent).bind(&owner).bind(&req.model_id).bind(&a.catalog.version).fetch_optional(&mut *tx).await?.ok_or(INVALID)?;
        // A replay is of its run's own day.
        date = day;
        Some(prefix)
    } else {
        None
    };
    capacity(&mut tx, &owner).await?;
    let (id, created): (i64, chrono::DateTime<chrono::Utc>) = sqlx::query_as(
        "INSERT INTO runs(owner,idem,request,model,release,attempt,status,base_path,kind,base_id)
         VALUES($1,$2,$3,$4,$5,$6,'Queued',$7,$8,$9) RETURNING id,created",
    )
    .bind(&owner)
    .bind(key)
    .bind(&raw)
    .bind(&req.model_id)
    .bind(&a.catalog.version)
    .bind(uuid::Uuid::new_v4().simple().to_string())
    .bind(base)
    .bind(op.kind())
    .bind(req.replay_from_run_id)
    .fetch_one(&mut *tx)
    .await?;
    let body = if let Some(sweep) = sweep {
        let (base, mode, name, count) = sweep.fields()?;
        let spec = &model.detail["view_spec"]["sweep"];
        if !spec.is_object() {
            return Err(INVALID);
        }
        json!({"id":id,"model_id":req.model_id,"base_run_id":base,"mode":mode,"param_name":name,"param_label":name,
        "variant_count":count,"status":"Queued","message":"","created_at":created,"started_at":null,"finished_at":null,
        "variants":[],"points":[],"x_axis":spec["x"],"y_axis":spec["y"],"table_metrics":spec["table_metrics"],"reading":spec["reading"],"frontier":spec["frontier"]})
    } else {
        json!({
            "id":id,"code":format!("TS-{id:04}"),"model_id":req.model_id,"release":a.catalog.version,"label":req.label.as_deref().unwrap_or("On demand"),"preset_id":req.preset_id,
            "status":"Queued","error":null,"message":"","created_at":created,"started_at":null,"finished_at":null,"seconds":null,
            "params":{},"requested_portfolios":req.portfolios,"parent_run_id":req.replay_from_run_id,"as_of_date":date,
            "portfolio_count":req.portfolios.as_ref().map_or(model.portfolios.len(),Vec::len),"has_results":false,"snapshot_id":null,
            "accepted_count":0,"fault_count":0,"rejected_count":0,"active_order_count":0,"proposal_count":0,"gross_notional_usd":0,
            "kpis":[],"top_rejection_reasons":[],"compliance_summary":[],"available_datasets":[],"plan":null,"sweep_id":promotion.map(|x|x.0),"variant_index":promotion.map(|x|x.1)
        })
    };
    if let Some((sweep, index)) = promotion {
        sqlx::query("UPDATE runs SET body=jsonb_set(body::jsonb,ARRAY['points',$2::int::text,'promoted_run_id'],to_jsonb($3::bigint))::text
           WHERE id=$1 AND owner=$4 AND kind='sweep'").bind(sweep).bind(index).bind(id).bind(&owner).execute(&mut *tx).await?;
    }
    sqlx::query("UPDATE runs SET body=$2,summary=$2 WHERE id=$1")
        .bind(id)
        .bind(body.to_string())
        .execute(&mut *tx)
        .await?;
    tx.commit().await?;
    a.notify.notify_one();
    Ok(receipt(op, id, &req.model_id, "Queued"))
}
fn receipt(op: Operation, id: i64, key: &str, status: &str) -> Response {
    (
        StatusCode::ACCEPTED,
        [(header::LOCATION, format!("/api/{}s/{id}", op.kind()))],
        Json(json!({"id":id,"model_id":key,"status":status})),
    )
        .into_response()
}

pub async fn cancel(
    State(a): State<Shared>,
    Extension(User(owner)): Extension<User>,
    Path(id): Path<i64>,
    headers: HeaderMap,
) -> Reply<Response> {
    if headers
        .get("x-trellis-request")
        .and_then(|v| v.to_str().ok())
        != Some("cancel")
    {
        return Err(INVALID);
    }
    let updated = sqlx::query(
        "UPDATE runs SET status='Cancelling',
         body=(body::jsonb || '{\"status\":\"Cancelling\"}')::text,
         summary=(summary::jsonb || '{\"status\":\"Cancelling\"}')::text
         WHERE id=$1 AND owner=$2 AND finished IS NULL AND kind='run'",
    )
    .bind(id)
    .bind(owner)
    .execute(&a.db)
    .await?;
    if updated.rows_affected() == 0 {
        return Err(Error(StatusCode::CONFLICT, "Run is missing or finished"));
    }
    a.notify.notify_one();
    Ok((
        StatusCode::ACCEPTED,
        Json(json!({"id":id,"status":"Cancelling"})),
    )
        .into_response())
}

pub async fn capacity(tx: &mut sqlx::Transaction<'_, sqlx::Postgres>, owner: &str) -> Reply<()> {
    let (total, mine): (i64, i64) = sqlx::query_as(
        "SELECT count(*),count(*) FILTER(WHERE owner=$1)
         FROM runs WHERE status IN ('Queued','Running','Cancelling')",
    )
    .bind(owner)
    .fetch_one(&mut **tx)
    .await?;
    if total >= 256 || mine >= 64 {
        return Err(BUSY);
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn grid_accepts_numeric_values_without_reencoding_request() {
        let input = r#"{"base_run_id":1,"mode":"grid","param_name":"example","values":[0.1,1.0]}"#;
        let grid: Sweep = serde_json::from_str(input).unwrap();
        assert_eq!(grid.fields().unwrap(), (1, "grid", Some("example"), 2));
    }
}
