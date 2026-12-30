//! One HTTP process with an independent, restartable dispatch loop.
mod actions;
mod api;
mod artifacts;
mod controller;
mod jobs;
mod releases;
mod reports;

use anyhow::{Context, Result, ensure};
use axum::{Router, body::Bytes, extract::DefaultBodyLimit, routing::get};
use chrono::NaiveDate;
use moka::future::Cache;
use serde::{Deserialize, Serialize};
use serde_json::{Value, json, value::RawValue};
use sqlx::{PgPool, postgres::PgPoolOptions};
use std::{collections::BTreeMap, env, net::SocketAddr, path::PathBuf, sync::Arc, time::Duration};
use tokio::{fs, sync::Semaphore};
use tracing::info;

#[derive(Deserialize)]
struct Catalog {
    #[serde(default)]
    trellis_version: String,
    contract: u8,
    version: String,
    image: String,
    // Keep the model registry’s presentation order.
    models: indexmap::IndexMap<String, Model>,
}

#[derive(Deserialize)]
struct Model {
    detail: Value,
    portfolios: Vec<Value>,
    #[serde(default)]
    days: Vec<NaiveDate>,
    /// What the model says a release of it is held to. The worker reads it, and the server only passes it on.
    #[serde(default)]
    release_checks: Option<Value>,
    #[serde(skip)]
    encoded: Bytes,
    #[serde(skip)]
    search: Vec<String>,
    #[serde(skip)]
    permitted: std::collections::HashSet<String>,
}

#[derive(Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
struct Request {
    model_id: String,
    preset_id: Option<String>,
    params: Option<Box<RawValue>>,
    label: Option<String>,
    portfolios: Option<Vec<String>>,
    as_of_date: Option<NaiveDate>,
    replay_from_run_id: Option<i64>,
}

#[derive(Serialize, Deserialize, Debug, Clone, Copy, PartialEq, Eq)]
enum OutcomeStatus {
    Completed,
    Partial,
    Rejected,
    Failed,
}

#[derive(Deserialize)]
struct Outcome {
    #[serde(skip)]
    batch: Option<String>,
    #[serde(skip)]
    report: Option<releases::Report>,
    contract: u8,
    id: i64,
    release: String,
    attempt: String,
    status: OutcomeStatus,
    snapshot_id: Option<String>,
    #[serde(default)]
    summary: BTreeMap<String, Value>,
    #[serde(default)]
    details: BTreeMap<String, Value>,
    error: Option<Value>,
    files: BTreeMap<String, u64>,
}

struct App {
    db: PgPool,
    root: PathBuf,
    catalog: Catalog,
    /// Releases that can be checked against the live catalogue. Nobody can start an ordinary run on one.
    candidates: Vec<Catalog>,
    reviewers: std::collections::BTreeSet<String>,
    users: BTreeMap<String, String>,
    documents: reports::Documents,
    reports: Arc<Semaphore>,
    downloads: Arc<Semaphore>,
    blobs: Cache<(String, i64, String), Bytes>,
    logs: Cache<(String, i64), Bytes>,
    terminal: Cache<(String, i64), Bytes>,
    notify: tokio::sync::Notify,
}
type Shared = Arc<App>;

fn cache<K: std::hash::Hash + Eq + Send + Sync + Clone + 'static>(bytes: u64) -> Cache<K, Bytes> {
    Cache::builder()
        .max_capacity(bytes)
        .time_to_live(Duration::from_secs(600))
        .weigher(|_: &K, v: &Bytes| v.len() as u32 + 256)
        .build()
}

fn safe_id(s: &str) -> bool {
    !s.is_empty()
        && s.len() <= 100
        && s.bytes()
            .all(|b| b.is_ascii_alphanumeric() || b == b'_' || b == b'-')
}

fn setting(name: &str, default: &str) -> String {
    env::var(name).unwrap_or_else(|_| default.into())
}

async fn database(url: &str, size: u32) -> Result<PgPool> {
    Ok(PgPoolOptions::new()
        .max_connections(size)
        .acquire_timeout(Duration::from_secs(3))
        .connect(url)
        .await?)
}

async fn read_catalog(path: &str) -> Result<(String, Catalog)> {
    let raw = fs::read_to_string(path).await?;
    let mut catalog: Catalog = serde_json::from_str(&raw)?;
    ensure!(
        catalog.contract == 1 && !catalog.version.is_empty() && !catalog.models.is_empty(),
        "unsupported catalog"
    );
    for (key, m) in &mut catalog.models {
        ensure!(
            safe_id(key) && m.detail["summary"]["model_id"] == *key,
            "invalid model id"
        );
        for item in &m.portfolios {
            let id = item["portfolio_id"]
                .as_str()
                .context("missing portfolio_id")?;
            ensure!(m.permitted.insert(id.to_owned()), "duplicate portfolio_id");
            m.search.push(item.to_string().to_lowercase());
        }
        ensure!(
            m.detail["view_spec"].is_null()
                || (m.detail["view_spec"]["model_id"] == *key
                    && m.detail["view_spec"]["spec_version"] == 1),
            "unsupported view definition"
        );
        m.encoded = Bytes::from(serde_json::to_vec(&m.detail)?);
    }
    Ok((raw, catalog))
}

#[tokio::main]
async fn main() -> Result<()> {
    tracing_subscriber::fmt()
        .with_env_filter(
            tracing_subscriber::EnvFilter::try_from_default_env()
                .unwrap_or_else(|_| "trellis_runner=info".into()),
        )
        .init();
    let addr: SocketAddr = setting("RUNNER_BIND", "127.0.0.1:8821").parse()?;
    // PORT: integrate the work identity provider and portfolio entitlements.
    let users: BTreeMap<String, String> = serde_json::from_str(&setting("RUNNER_USERS", "{}"))?;
    ensure!(
        !users.is_empty() || (addr.ip().is_loopback() && setting("RUNNER_DEMO", "") == "1"),
        "configure RUNNER_USERS or opt in to loopback demo mode"
    );
    ensure!(
        users
            .iter()
            .all(|(id, token)| safe_id(id) && token.len() >= 24),
        "invalid principal or short token"
    );
    ensure!(
        users
            .values()
            .collect::<std::collections::BTreeSet<_>>()
            .len()
            == users.len(),
        "duplicate credential"
    );
    // PORT: name who may review a release, from the work identity provider's groups.
    let reviewers = releases::reviewers(&setting("RUNNER_REVIEWERS", ""), &users)?;
    let (raw, catalog) = read_catalog(&env::var("RUNNER_CATALOG")?).await?;
    let mut releases = vec![(raw, catalog)];
    for path in setting("RUNNER_CANDIDATES", "")
        .split(',')
        .filter(|p| !p.is_empty())
    {
        releases.push(read_catalog(path).await?);
    }
    let root = PathBuf::from(env::var("RUNNER_ROOT")?);
    fs::create_dir_all(&root).await?;
    let root = fs::canonicalize(root).await?;
    let url = env::var("DATABASE_URL")?;
    let db = database(&url, 16).await.context("connect to run index")?;
    let control = database(&url, 4).await?;
    let mut tx = db.begin().await?;
    sqlx::query("SELECT pg_advisory_xact_lock(4288821)")
        .execute(&mut *tx)
        .await?;
    sqlx::raw_sql(include_str!("schema.sql"))
        .execute(&mut *tx)
        .await?;
    for (raw, catalog) in &releases {
        sqlx::query(
            "INSERT INTO releases(version,image,catalog) VALUES ($1,$2,$3) ON CONFLICT DO NOTHING",
        )
        .bind(&catalog.version)
        .bind(&catalog.image)
        .bind(raw)
        .execute(&mut *tx)
        .await?;
        let same: bool = sqlx::query_scalar("SELECT catalog=$2 FROM releases WHERE version=$1")
            .bind(&catalog.version)
            .bind(raw)
            .fetch_one(&mut *tx)
            .await?;
        ensure!(same, "a release is immutable, assign a new version");
    }
    tx.commit().await?;
    let mut releases = releases.into_iter().map(|(_, catalog)| catalog);
    let catalog = releases.next().context("missing catalog")?;
    let app = Arc::new(App {
        db,
        root,
        catalog,
        candidates: releases.collect(),
        reviewers,
        users,
        documents: reports::cache(),
        reports: Arc::new(Semaphore::new(3)),
        downloads: Arc::new(Semaphore::new(32)),
        blobs: cache(64 << 20),
        logs: cache(8 << 20),
        terminal: Cache::builder()
            .max_capacity(16 << 20)
            .time_to_live(Duration::from_secs(3))
            .weigher(|_, v: &Bytes| v.len() as u32 + 256)
            .build(),
        notify: Default::default(),
    });
    // A lost notification can stale a displayed count for at most one short TTL.
    // Order validation always reads the authoritative ledger under lock.
    tokio::spawn(actions::watch_orders(url, app.terminal.clone()));
    let backend = jobs::Backend::open(&app.catalog.image).await?;
    let slots: i64 = setting("RUNNER_SLOTS", "2").parse()?;
    ensure!((1..=64).contains(&slots), "slots must be 1..64");
    let resources = |kind: api::Operation| {
        Router::new()
            .route("/", get(api::list).post(api::submit))
            .route("/{id}", get(api::read))
            .layer(axum::Extension(kind))
    };
    let mut router = Router::new()
        .merge(actions::router())
        .merge(reports::router())
        .merge(releases::router())
        .route(
            "/api/openapi.json",
            get(|| async { api::encoded(include_str!("../ui/openapi.json")) }),
        )
        .route("/api/health", get(api::health))
        .route("/api/models", get(api::models))
        .route("/api/models/{model}", get(api::model))
        .route("/api/models/{model}/portfolios", get(api::book))
        .nest("/api/runs", resources(api::Operation::Run))
        .route(
            "/api/sweeps/{id}/promote/{index}",
            axum::routing::post(api::promote),
        )
        .nest("/api/sweeps", resources(api::Operation::Sweep))
        .route("/api/runs/{id}/model", get(api::pinned))
        .route("/api/runs/{id}/cancel", axum::routing::post(api::cancel))
        .route("/api/runs/{id}/logs", get(artifacts::logs))
        .route("/api/runs/{id}/manifest", get(artifacts::snapshot))
        .route("/api/runs/{id}/files/{*name}", get(artifacts::file))
        .route("/api/runs/{id}/analysis/{name}", get(artifacts::analysis));
    router = router.route(
        "/api/{*missing}",
        get(|| async { axum::http::StatusCode::NOT_FOUND }),
    );
    if let Ok(dir) = env::var("RUNNER_UI") {
        use tower_http::services::{ServeDir, ServeFile};
        let index = PathBuf::from(&dir).join("index.html");
        router = router.fallback_service(ServeDir::new(dir).fallback(ServeFile::new(index)));
    }
    let router = router
        .layer(DefaultBodyLimit::max(128 * 1024))
        .layer(axum::middleware::from_fn_with_state(app.clone(), api::auth))
        .with_state(app.clone());
    let listener = tokio::net::TcpListener::bind(addr).await?;
    info!(%addr,"runner ready");
    let dispatch = controller::serve(app, control, backend, slots);
    let (stop, stopped) = tokio::sync::oneshot::channel();
    let server = axum::serve(listener, router)
        .with_graceful_shutdown(async {
            let _ = stopped.await;
        })
        .into_future();
    tokio::pin!(server);
    let mut terminate = tokio::signal::unix::signal(tokio::signal::unix::SignalKind::terminate())?;
    tokio::select! {
        result=&mut server=>return Ok(result?),
        ()=dispatch=>anyhow::bail!("dispatcher stopped"),
        _=tokio::signal::ctrl_c()=>(),
        _=terminate.recv()=>(),
    }
    // Stop claiming leases. A successor can observe the deterministic Job name.
    let _ = stop.send(());
    if let Ok(result) = tokio::time::timeout(Duration::from_secs(10), server).await {
        result?;
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn preserve_parameter_literals_and_reject_execution_controls() {
        let raw = r#"{"model_id":"x","params":{"integer":1.0,"value":100.000000000000001}}"#;
        let req: Request = serde_json::from_str(raw).unwrap();
        assert_eq!(
            req.params.unwrap().get(),
            r#"{"integer":1.0,"value":100.000000000000001}"#
        );
        for field in [
            "command",
            "image",
            "owner",
            "volume",
            "attempt",
            "namespace",
            "serviceAccountName",
        ] {
            let value = json!({"model_id":"x",field:"arbitrary"});
            assert!(serde_json::from_value::<Request>(value).is_err());
        }
    }
}
