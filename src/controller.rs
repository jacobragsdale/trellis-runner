use crate::{
    artifacts::valid_path,
    jobs::{Backend, Observed},
    *,
};
use futures_util::StreamExt;
use std::{io::ErrorKind, path::Path};
use tracing::{error, warn};

#[derive(sqlx::FromRow)]
pub struct Work {
    pub id: i64,
    pub attempt: String,
    pub release: String,
    kind: String,
    model: String,
    pub image: String,
    pub context: Value,
    pub compare_path: Option<String>,
    pub base_path: Option<String>,
    pub job_uid: Option<String>,
    status: String,
    request: String,
    body: Value,
    lease_by: String,
    age: f64,
}
impl Work {
    pub fn cancelling(&self) -> bool {
        self.status == "Cancelling"
    }
    /// The saved runs a release check or a trial reads, and where each is stored.
    pub fn bases(&self) -> Vec<(i64, &str)> {
        self.context["bases"]
            .as_array()
            .into_iter()
            .flatten()
            .filter_map(|b| Some((b["run_id"].as_i64()?, b["prefix"].as_str()?)))
            .collect()
    }
}

pub async fn serve(app: Shared, pool: PgPool, backend: Backend, slots: i64) {
    loop {
        match claim(&pool, slots).await {
            Ok(tasks) => {
                futures_util::stream::iter(tasks)
                    .for_each_concurrent(8, |work| {
                        reconcile_claim(&pool, &backend, &app.root, work)
                    })
                    .await;
            }
            Err(e) => error!(error=%e,"claim failed"),
        }
        tokio::select! {_=app.notify.notified()=>(),_=tokio::time::sleep(Duration::from_millis(450))=>()}
    }
}

async fn reconcile_claim(pool: &PgPool, backend: &Backend, root: &Path, w: Work) {
    let check = reconcile(pool, backend, root, &w);
    match tokio::time::timeout(Duration::from_secs(20), check).await {
        Ok(Ok(())) => return,
        Ok(Err(e)) => error!(id=w.id,error=%e,"reconciliation failed"),
        Err(_) => warn!(id = w.id, "reconciliation timed out"),
    }
    if w.age > 960.0 && !w.cancelling() {
        let _ = finish(
            pool,
            &w,
            None,
            "Failed",
            "Unable to reconcile the Job before its deadline",
        )
        .await;
        return;
    }
    // An uncertain create is always rechecked under the same deterministic name.
    let _ = sqlx::query(
        "UPDATE runs SET lease_until=now()+interval '3 seconds' WHERE id=$1 AND lease_by=$2",
    )
    .bind(w.id)
    .bind(&w.lease_by)
    .execute(pool)
    .await;
}

async fn claim(pool: &PgPool, slots: i64) -> Result<Vec<Work>> {
    let mut tx = pool.begin().await?;
    sqlx::query("SELECT pg_advisory_xact_lock(4288823)")
        .execute(&mut *tx)
        .await?;
    let active: i64 =
        sqlx::query_scalar("SELECT count(*) FROM runs WHERE status IN ('Running','Cancelling')")
            .fetch_one(&mut *tx)
            .await?;
    if active < slots {
        sqlx::query("WITH next AS (SELECT id FROM runs WHERE status='Queued' ORDER BY id LIMIT $1 FOR UPDATE SKIP LOCKED)
            UPDATE runs SET status='Running',started=now(),
            body=(body::jsonb || jsonb_build_object('status','Running','started_at',now()))::text,
            summary=(summary::jsonb || jsonb_build_object('status','Running','started_at',now()))::text
            WHERE id IN (SELECT id FROM next)")
            .bind(slots-active).execute(&mut *tx).await?;
    }
    let work=sqlx::query_as::<_,Work>("WITH next AS (SELECT id FROM runs WHERE status IN ('Running','Cancelling')
          AND (lease_until IS NULL OR lease_until<=now()) ORDER BY lease_until NULLS FIRST,id LIMIT 8 FOR UPDATE SKIP LOCKED)
        UPDATE runs r SET lease_by=$1,lease_until=now()+interval '30 seconds' FROM releases m
        WHERE r.id IN (SELECT id FROM next) AND r.release=m.version
        RETURNING r.id,r.attempt,r.release,r.kind,r.model,r.status,r.base_path,r.context,r.compare_path,r.job_uid,r.request,r.body::json,r.lease_by,m.image,extract(epoch FROM now()-coalesce(r.started,r.created))::float8 AS age")
        .bind(uuid::Uuid::new_v4().to_string()).fetch_all(&mut *tx).await?;
    tx.commit().await?;
    Ok(work)
}

async fn reconcile(pool: &PgPool, backend: &Backend, root: &Path, w: &Work) -> Result<()> {
    let dir = root.join(&w.attempt);
    if !w.cancelling() && w.job_uid.is_none() && w.age > 900.0 {
        return finish(pool, w, None, "Failed", "Dispatch deadline exceeded").await;
    }
    if !w.cancelling() && w.job_uid.is_none() {
        fs::create_dir_all(&dir).await?;
        let raw = RawValue::from_string(w.request.clone())?;
        #[derive(Serialize)]
        struct Envelope<'a> {
            contract: u8,
            id: i64,
            attempt: &'a str,
            release: &'a str,
            request: &'a RawValue,
            context: &'a Value,
            operation: &'a str,
            model_id: &'a str,
        }
        let bytes = serde_json::to_vec(&Envelope {
            contract: 1,
            id: w.id,
            attempt: &w.attempt,
            release: &w.release,
            request: &raw,
            context: &w.context,
            operation: &w.kind,
            model_id: &w.model,
        })?;
        let temp = dir.join(format!("{}.tmp", w.lease_by));
        fs::write(&temp, bytes).await?;
        fs::rename(temp, dir.join("request.json")).await?;
    }
    match backend.observe(w, root).await? {
        Observed::Running(uid) => {
            sqlx::query("UPDATE runs SET job_uid=$2,lease_until=now()+interval '400 milliseconds' WHERE id=$1 AND lease_by=$3")
                .bind(w.id).bind(uid).bind(&w.lease_by).execute(pool).await?;
            Ok(())
        }
        Observed::Gone => finish(pool, w, None, "Cancelled", "Cancelled by caller").await,
        Observed::Complete | Observed::Failed => {
            for path in pod_dirs(&dir).await? {
                match outcome(&path, w).await {
                    Ok(o) => {
                        let prefix = format!(
                            "{}/{}",
                            w.attempt,
                            path.file_name().unwrap().to_string_lossy()
                        );
                        let status = serde_json::to_value(o.status)?;
                        return finish(pool, w, Some((o, prefix)), status.as_str().unwrap(), "")
                            .await;
                    }
                    Err(e) => warn!(id=w.id,error=%e,"no valid outcome for pod"),
                }
            }
            // Storage visibility can lag the completion event.
            let since:f64=sqlx::query_scalar("UPDATE runs SET observed_end=coalesce(observed_end,now()),lease_until=now()+interval '1 second' WHERE id=$1 AND lease_by=$2 RETURNING extract(epoch FROM now()-observed_end)::float8")
                .bind(w.id).bind(&w.lease_by).fetch_one(pool).await?;
            if since >= 5.0 {
                finish(
                    pool,
                    w,
                    None,
                    "Failed",
                    "Job terminated without a valid outcome",
                )
                .await?
            }
            Ok(())
        }
    }
}

pub async fn pod_dirs(dir: &Path) -> std::io::Result<Vec<PathBuf>> {
    let mut entries = match fs::read_dir(dir).await {
        Ok(e) => e,
        Err(e) if e.kind() == ErrorKind::NotFound => return Ok(vec![]),
        Err(e) => return Err(e),
    };
    let mut dirs = vec![];
    while let Some(entry) = entries.next_entry().await? {
        if safe_id(&entry.file_name().to_string_lossy()) && entry.file_type().await?.is_dir() {
            dirs.push(entry.path());
        }
    }
    dirs.sort();
    Ok(dirs)
}
async fn outcome(path: &Path, w: &Work) -> Result<Outcome> {
    use tokio::io::AsyncReadExt;
    let mut data = vec![];
    fs::File::open(path.join("outcome.json"))
        .await?
        .take(2_097_153)
        .read_to_end(&mut data)
        .await?;
    ensure!(data.len() <= 2_097_152, "manifest too large");
    let mut o: Outcome = serde_json::from_slice(&data)?;
    ensure!(
        o.contract == 1 && o.id == w.id && o.release == w.release && o.attempt == w.attempt,
        "wrong execution"
    );
    ensure!(
        w.kind != "run" || o.status == OutcomeStatus::Failed || o.snapshot_id.is_some(),
        "missing snapshot"
    );
    if let Some(e) = &o.error {
        ensure!(
            o.status == OutcomeStatus::Failed
                && e["message"].is_string()
                && e["code"].is_string()
                && e["fields"].is_array()
                && e["retryable"].is_boolean(),
            "invalid error"
        );
    }
    if let Some(sid) = &o.snapshot_id {
        ensure!(
            safe_id(sid) && o.files.contains_key(&format!("snapshots/{sid}/run.json")),
            "incomplete snapshot"
        );
    }
    if matches!(w.kind.as_str(), "comparison" | "paper") {
        ensure!(
            o.summary.is_empty() && o.details.is_empty() && o.snapshot_id.is_none(),
            "unexpected action metadata"
        );
        if o.status != OutcomeStatus::Failed {
            ensure!(
                o.status == OutcomeStatus::Completed,
                "unexpected action status"
            );
            if w.kind == "paper" {
                ensure!(
                    o.files.get("batch.json").is_some_and(|n| *n <= 32 << 20),
                    "invalid batch"
                );
            } else {
                ensure!(
                    ["comparison.json", "analysis/trades", "analysis/breakdown"]
                        .iter()
                        .all(|name| o.files.contains_key(*name)),
                    "missing comparison"
                );
            }
        }
    } else if matches!(w.kind.as_str(), "release_check" | "release_trial") {
        let name = if w.kind == "release_check" {
            "release.json"
        } else {
            "trial.json"
        };
        ensure!(
            o.summary.is_empty()
                && o.details.is_empty()
                && o.snapshot_id.is_none()
                && (o.status == OutcomeStatus::Failed
                    || o.status == OutcomeStatus::Completed
                        && o.files.get(name).is_some_and(|n| *n <= 8 << 20)),
            "invalid release output"
        );
    } else if w.kind == "sweep" {
        ensure!(
            o.snapshot_id.is_none()
                && o.summary.is_empty()
                && o.details
                    .keys()
                    .all(|k| matches!(k.as_str(), "variants" | "points" | "param_label")),
            "invalid sweep output"
        );
        if o.status != OutcomeStatus::Failed {
            let count = w.body["variant_count"].as_u64().context("missing count")? as usize;
            ensure!(
                o.status == OutcomeStatus::Completed
                    && ["points", "variants"].iter().all(|k| o
                        .details
                        .get(*k)
                        .and_then(Value::as_array)
                        .is_some_and(|v| v.len() == count)),
                "incomplete sweep"
            );
        }
    } else {
        // The model supplies analysis values, never identity, timing, or lifecycle fields.
        ensure!(
            o.summary.keys().all(|key| matches!(
                key.as_str(),
                "params"
                    | "portfolio_count"
                    | "accepted_count"
                    | "rejected_count"
                    | "fault_count"
                    | "proposal_count"
                    | "gross_notional_usd"
                    | "kpis"
            )),
            "invalid summary key"
        );
        ensure!(
            o.details.keys().all(|key| matches!(
                key.as_str(),
                "compliance_summary" | "plan" | "top_rejection_reasons" | "available_datasets"
            )),
            "invalid detail key"
        );
        if o.snapshot_id.is_some() {
            let tables = o
                .details
                .get("available_datasets")
                .and_then(Value::as_array)
                .context("missing dataset index")?;
            for table in tables {
                let name = table["name"].as_str().context("invalid dataset")?;
                ensure!(
                    safe_id(name) && o.files.contains_key(&format!("analysis/{name}")),
                    "missing dataset"
                );
            }
        }
    }
    ensure!(o.files.len() <= 2048, "too many objects");
    let parent = fs::canonicalize(path).await?;
    for (name, len) in &o.files {
        ensure!(valid_path(name), "invalid file path");
        let file = parent.join(name);
        ensure!(fs::canonicalize(&file).await? == file, "linked artifact");
        let m = fs::metadata(file).await?;
        ensure!(m.is_file() && m.len() == *len, "incorrect file length");
    }
    if w.kind == "paper" && o.status == OutcomeStatus::Completed {
        let raw = fs::read_to_string(parent.join("batch.json")).await?;
        actions::check_batch(&raw)?;
        o.batch = Some(raw);
    }
    if w.kind == "release_check" && o.status == OutcomeStatus::Completed {
        let raw = fs::read(parent.join("release.json")).await?;
        let report: releases::Report = serde_json::from_slice(&raw)?;
        report.check_against(&w.context)?;
        o.report = Some(report);
    }
    Ok(o)
}

async fn finish(
    pool: &PgPool,
    w: &Work,
    result: Option<(Outcome, String)>,
    status: &str,
    message: &str,
) -> Result<()> {
    let mut tx = pool.begin().await?;
    let mut status = status;
    let mut body = w.body.clone();
    let mut files = json!({});
    let mut prefix = None;
    body["message"] = json!(message);
    let mut details = BTreeMap::new();
    if let Some((o, p)) = result {
        if let Some(batch) = o.batch {
            let base=sqlx::query_scalar::<_,i64>("SELECT base_id FROM runs WHERE id=$1 AND lease_by=$2 AND status=$3 AND finished IS NULL FOR UPDATE")
                .bind(w.id).bind(&w.lease_by).bind(&w.status).fetch_optional(&mut *tx).await?;
            let Some(base) = base else { return Ok(()) };
            match actions::record(&mut tx, base, w.id, &batch, &w.context).await? {
                Some(receipt) => body["receipt"] = receipt,
                None => {
                    status = "Failed";
                    body["message"] =
                        json!("Orders changed during validation. Refresh and submit again.");
                }
            }
        }
        if let Some(report) = o.report {
            body["report"] = json!(report);
        }
        files = json!(o.files);
        prefix = Some(p);
        for (key, value) in o.summary {
            body[&key] = value;
        }
        body["has_results"] = json!(o.snapshot_id.is_some());
        body["snapshot_id"] = json!(o.snapshot_id);
        if let Some(e) = o.error {
            body["message"] = e["message"].clone();
            body["error"] = e;
        }
        details = o.details;
    }
    body["status"] = json!(status);
    body["finished_at"] = json!(chrono::Utc::now());
    body["seconds"] = json!(w.age);
    let summary = body.to_string();
    for (key, value) in details {
        body[&key] = value;
    }
    sqlx::query("UPDATE runs SET status=$3,finished=now(),prefix=$4,files=$5,body=$6,summary=$7,lease_until=NULL
        WHERE id=$1 AND lease_by=$2 AND status=$8 AND finished IS NULL")
        .bind(w.id).bind(&w.lease_by).bind(status).bind(prefix).bind(files).bind(body.to_string()).bind(summary).bind(&w.status)
        .execute(&mut *tx).await?;
    tx.commit().await?;
    info!(id = w.id, status, "run reconciled");
    Ok(())
}

#[cfg(test)]
pub mod tests {
    use super::*;

    pub fn work() -> Work {
        Work {
            id: 12,
            attempt: "a".repeat(32),
            release: "v1".into(),
            kind: "run".into(),
            model: "sample".into(),
            image: "image".into(),
            base_path: None,
            context: json!({}),
            compare_path: None,
            job_uid: None,
            status: "Running".into(),
            request: "{}".into(),
            body: json!({}),
            lease_by: "owner".into(),
            age: 0.0,
        }
    }

    async fn publish(path: &Path, doc: &Value) -> Result<Outcome> {
        fs::write(path.join("outcome.json"), doc.to_string()).await?;
        outcome(path, &work()).await
    }

    #[tokio::test]
    async fn reject_stale_malformed_or_partial_results() {
        let dir = env::current_dir()
            .unwrap()
            .join("target")
            .join(uuid::Uuid::new_v4().to_string());
        fs::create_dir_all(dir.join("snapshots/i")).await.unwrap();
        let mut doc = json!({"contract":1,"id":12,"release":"v1","attempt":work().attempt,"status":"Completed",
            "snapshot_id":"i","details":{"available_datasets":[{"name":"t"}]},
            "files":{"snapshots/i/run.json":2,"analysis/t":3}});
        assert!(publish(&dir, &doc).await.is_err());
        fs::write(dir.join("snapshots/i/run.json"), b"{}")
            .await
            .unwrap();
        fs::create_dir(dir.join("analysis")).await.unwrap();
        fs::write(dir.join("analysis/t"), b"abc").await.unwrap();
        assert!(publish(&dir, &doc).await.is_ok());
        for (key, value) in [
            ("id", json!(13)),
            ("attempt", json!("old")),
            ("release", json!("v2")),
            ("contract", json!(2)),
            ("status", json!("Running")),
            ("summary", json!({"id":4})),
            ("details", json!({"status":"Completed"})),
        ] {
            let mut modified = doc.clone();
            modified[key] = value;
            assert!(publish(&dir, &modified).await.is_err(), "{key}");
        }
        doc["files"]["analysis/t"] = json!(8);
        assert!(publish(&dir, &doc).await.is_err());
        doc["files"]["analysis/t"] = json!(3);
        doc["files"]["../other"] = json!(0);
        assert!(publish(&dir, &doc).await.is_err());
        fs::remove_dir_all(dir).await.unwrap();
    }
}
