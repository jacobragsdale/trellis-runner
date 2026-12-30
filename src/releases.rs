//! A release check holds a candidate release against the live one. The comparison runs as a Job on the candidate's image.
//! The verdict is decided here, from what the Job measured and what the reviewer answered.
//!
//! Two people can read a check: its owner, who started it on their own saved runs, and the one reviewer they named. Only
//! the reviewer can answer, mark differences or sign. Being named gives nobody access to the owner's runs themselves.
use crate::{
    api::{Error, INVALID, MISSING, Reply, User},
    *,
};
use axum::{
    Extension, Json,
    extract::{Path, Query, State},
    http::{HeaderMap, StatusCode, header},
    response::{IntoResponse, Response},
    routing::post,
};
use chrono::{DateTime, Utc};
use sqlx::PgConnection;
use std::collections::{BTreeSet, HashMap, HashSet};

const NOT_REVIEWER: Error = Error(
    StatusCode::FORBIDDEN,
    "Only the reviewer named on this check can do that.",
);
const SIGNED: Error = Error(
    StatusCode::CONFLICT,
    "This check is signed off, so it cannot change. Start a new check.",
);
const UNFINISHED: Error = Error(
    StatusCode::CONFLICT,
    "This check has no results to review yet.",
);

pub fn router() -> Router<Shared> {
    Router::new()
        .route("/api/release-checks", get(list).post(start))
        .route("/api/release-checks/options", get(options))
        .route("/api/release-checks/{id}", get(read))
        .route("/api/release-checks/{id}/model", get(model))
        .route("/api/release-checks/{id}/saved-runs/{run}", get(saved_run))
        .route(
            "/api/release-checks/{id}/differences/{run}/{portfolio}",
            get(difference),
        )
        .route("/api/release-checks/{id}/reviews", post(review))
        .route("/api/release-checks/{id}/answers", post(answer))
        .route("/api/release-checks/{id}/trials", post(try_it))
        .route("/api/release-checks/{id}/trials/{trial}", get(trial))
        .route("/api/release-checks/{id}/sign-off", post(sign_off))
        .route("/api/release-checks/{id}/record", get(record))
}

/// Who may be named as a reviewer. With no users the only caller is the demo's.
pub fn reviewers(setting: &str, users: &BTreeMap<String, String>) -> Result<BTreeSet<String>> {
    if users.is_empty() {
        return Ok(["demo".to_owned()].into());
    }
    let named: BTreeSet<String> = setting
        .split(',')
        .map(str::trim)
        .filter(|name| !name.is_empty())
        .map(String::from)
        .collect();
    ensure!(
        named.iter().all(|name| users.contains_key(name)),
        "a reviewer is not a configured user"
    );
    Ok(named)
}

// What the Job reports.

#[derive(Deserialize, Serialize, Clone, Copy, PartialEq, Eq, Debug)]
#[serde(rename_all = "lowercase")]
pub enum Standing {
    Pass,
    Fail,
    /// Nobody has answered yet.
    Person,
}

#[derive(Deserialize, Serialize, Clone, Copy, PartialEq, Eq, Debug)]
#[serde(rename_all = "lowercase")]
enum Ended {
    Changed,
    Failed,
}

#[derive(Deserialize, Serialize)]
struct Day {
    run_id: i64,
    as_of_date: String,
    portfolio_count: usize,
    matched_count: usize,
    error: Option<String>,
}

#[derive(Deserialize, Serialize)]
struct Item {
    run_id: i64,
    portfolio_id: String,
    outcome: Ended,
    before_status: Option<String>,
    after_status: Option<String>,
    headline: String,
}

#[derive(Deserialize, Serialize)]
struct Measured {
    id: String,
    status: Standing,
    measured: Option<f64>,
    detail: String,
}

#[derive(Deserialize, Serialize)]
pub struct Report {
    days: Vec<Day>,
    items: Vec<Item>,
    checks: Vec<Measured>,
}

impl Report {
    /// The candidate's own image wrote this. It must account for every saved run, every portfolio and every check that
    /// was asked for, so that nothing can go missing without a trace.
    pub fn check_against(&self, context: &Value) -> Result<()> {
        let asked = context["bases"].as_array().context("missing saved runs")?;
        ensure!(
            !asked.is_empty()
                && asked.len() == self.days.len()
                && asked
                    .iter()
                    .zip(&self.days)
                    .all(|(base, day)| base["run_id"] == day.run_id
                        && base["portfolio_count"] == day.portfolio_count),
            "the report does not cover the saved runs"
        );
        let mut seen = HashSet::new();
        for item in &self.items {
            ensure!(
                seen.insert((item.run_id, &item.portfolio_id)),
                "a difference is repeated"
            );
        }
        let mut listed = 0;
        for day in &self.days {
            let items = || self.items.iter().filter(|i| i.run_id == day.run_id);
            listed += items().count();
            // A portfolio only the candidate has is listed, and is not one of the saved run's.
            let differing = items()
                .filter(|i| day.error.is_some() || i.before_status.is_some())
                .count();
            ensure!(
                day.matched_count + differing == day.portfolio_count
                    && (day.error.is_none() || items().all(|i| i.outcome == Ended::Failed)),
                "the report does not account for every portfolio"
            );
        }
        ensure!(
            listed == self.items.len(),
            "a difference is of no saved run"
        );
        let rules = context["policy"]["checks"]
            .as_array()
            .context("missing checks")?;
        ensure!(
            rules.len() == self.checks.len()
                && rules.iter().zip(&self.checks).all(|(rule, found)| {
                    rule["id"] == found.id
                        && match found.status {
                            Standing::Pass => rule["kind"] != "question",
                            Standing::Fail => rule["kind"] != "question" && rule["over"] == "fail",
                            Standing::Person => {
                                rule["kind"] == "question" || rule["over"] == "person"
                            }
                        }
                }),
            "the report does not answer every check"
        );
        Ok(())
    }
}

// What it comes to.

#[derive(Serialize, Clone, Copy, PartialEq, Eq, Debug)]
#[serde(rename_all = "snake_case")]
enum Verdict {
    Pending,
    NotReady,
    NeedsReview,
    Ready,
}

#[derive(Default)]
struct Tally {
    /// Labels of the checks that failed, by measure or by answer.
    failed_checks: Vec<String>,
    open_checks: Vec<String>,
    results: usize,
    matched: usize,
    changed: usize,
    failed: usize,
    expected: usize,
    problems: usize,
    unreviewed: usize,
}

fn some(count: usize, noun: &str) -> String {
    format!("{count} {noun}{}", if count == 1 { "" } else { "s" })
}

/// The verdict, and each thing that stands in the way of `Ready`. A changed result is only in the way until someone has
/// looked at it: a release changes results on purpose.
fn judge(status: &str, tally: &Tally) -> (Verdict, Vec<String>) {
    if matches!(status, "Queued" | "Running" | "Cancelling") {
        return (Verdict::Pending, vec!["The check is still running.".into()]);
    }
    if status != "Completed" || tally.results == 0 {
        return (
            Verdict::NotReady,
            vec!["The check did not finish, so nothing was compared.".into()],
        );
    }
    let mut stops = vec![];
    if tally.failed > 0 {
        stops.push(format!(
            "The candidate could not solve {}.",
            some(tally.failed, "result")
        ));
    }
    for label in &tally.failed_checks {
        stops.push(format!("Failed: {label}."));
    }
    if tally.problems > 0 {
        stops.push(format!(
            "{} marked as a problem.",
            some(tally.problems, "difference")
        ));
    }
    let stopped = !stops.is_empty();
    if tally.unreviewed > 0 {
        stops.push(format!(
            "{} not reviewed yet.",
            some(tally.unreviewed, "difference")
        ));
    }
    for label in &tally.open_checks {
        stops.push(format!("Not answered: {label}."));
    }
    let verdict = if stopped {
        Verdict::NotReady
    } else if stops.is_empty() {
        Verdict::Ready
    } else {
        Verdict::NeedsReview
    };
    (verdict, stops)
}

#[derive(sqlx::FromRow)]
struct Row {
    id: i64,
    owner: String,
    model: String,
    status: String,
    body: Value,
    context: Value,
    created: DateTime<Utc>,
    finished: Option<DateTime<Utc>>,
    reviewer: String,
    live: String,
    live_image: String,
    candidate: String,
    candidate_image: String,
}

#[derive(sqlx::FromRow, Serialize, Clone)]
struct Said {
    #[serde(skip)]
    run_id: i64,
    #[serde(skip)]
    about: String,
    decision: String,
    note: String,
    by: String,
    at: DateTime<Utc>,
}

/// A check as it stands, read in one place so that the page, the refusal and the signed record always agree.
struct Check {
    row: Row,
    report: Option<Report>,
    reviews: HashMap<(i64, String), Said>,
    answers: HashMap<String, Said>,
    trials: Vec<Value>,
    signed: Option<Value>,
}

const ROWS: &str =
    "SELECT r.id,r.owner,r.model,r.status,r.body::json AS body,r.context,r.created,r.finished,
    c.reviewer,c.live,l.image AS live_image,c.candidate,n.image AS candidate_image
    FROM release_checks c JOIN runs r ON r.id=c.run_id
    JOIN releases l ON l.version=c.live JOIN releases n ON n.version=c.candidate
    WHERE (r.owner=$1 OR c.reviewer=$1)";

/// The one gate every read and every action passes. A caller who is neither the owner nor the reviewer is told that the
/// check does not exist.
async fn find(db: &mut PgConnection, user: &User, id: i64, lock: bool) -> Reply<Row> {
    let tail = if lock { " FOR UPDATE OF c" } else { "" };
    sqlx::query_as(&format!("{ROWS} AND r.id=$2{tail}"))
        .bind(&user.0)
        .bind(id)
        .fetch_optional(db)
        .await?
        .ok_or(MISSING)
}

impl Check {
    async fn load(db: &mut PgConnection, row: Row) -> Reply<Self> {
        let reviews = sqlx::query_as::<_, Said>(
            "SELECT run_id,portfolio_id AS about,decision,note,by,at FROM release_reviews WHERE check_id=$1",
        )
        .bind(row.id)
        .fetch_all(&mut *db)
        .await?;
        let answers = sqlx::query_as::<_, Said>(
            "SELECT 0::bigint AS run_id,rule_id AS about,decision,note,by,at FROM release_answers WHERE check_id=$1",
        )
        .bind(row.id)
        .fetch_all(&mut *db)
        .await?;
        let trials = sqlx::query_scalar(
            "SELECT json_build_object('id',id,'status',status,'by',context->>'by','created_at',created,
             'run_id',request::json->'run_id','portfolio_id',request::json->'portfolio_id')
             FROM runs WHERE kind='release_trial' AND base_id=$1 ORDER BY id DESC LIMIT 200",
        )
        .bind(row.id)
        .fetch_all(&mut *db)
        .await?;
        let signed = sqlx::query_scalar(
            "SELECT json_build_object('signed_by',signed_by,'signed_at',signed_at,'note',record::json->>'note','sha256',sha256)
             FROM release_signoffs WHERE check_id=$1",
        )
        .bind(row.id)
        .fetch_optional(&mut *db)
        .await?;
        let report = row
            .body
            .get("report")
            .map(Report::deserialize)
            .transpose()
            .map_err(|_| Error(StatusCode::INTERNAL_SERVER_ERROR, "Invalid release report"))?;
        Ok(Self {
            row,
            report,
            reviews: reviews
                .into_iter()
                .map(|s| ((s.run_id, s.about.clone()), s))
                .collect(),
            answers: answers.into_iter().map(|s| (s.about.clone(), s)).collect(),
            trials,
            signed,
        })
    }

    fn standing(&self, found: &Measured) -> Standing {
        match (found.status, self.answers.get(&found.id)) {
            // An answer settles what was left to a person. It never overrules a measured failure.
            (Standing::Person, Some(said)) if said.decision == "pass" => Standing::Pass,
            (Standing::Person, Some(_)) => Standing::Fail,
            (status, _) => status,
        }
    }

    fn rules(&self) -> impl Iterator<Item = (&Value, &Measured)> {
        self.row.context["policy"]["checks"]
            .as_array()
            .into_iter()
            .flatten()
            .zip(self.report.iter().flat_map(|r| &r.checks))
    }

    fn tally(&self) -> Tally {
        let mut tally = Tally::default();
        let Some(report) = &self.report else {
            return tally;
        };
        for day in &report.days {
            tally.results += day.portfolio_count;
            tally.matched += day.matched_count;
        }
        for item in &report.items {
            match item.outcome {
                Ended::Changed => tally.changed += 1,
                Ended::Failed => tally.failed += 1,
            }
            match self
                .reviews
                .get(&(item.run_id, item.portfolio_id.clone()))
                .map(|s| s.decision.as_str())
            {
                Some("expected") => tally.expected += 1,
                Some(_) => tally.problems += 1,
                None => tally.unreviewed += 1,
            }
        }
        for (rule, found) in self.rules() {
            let label = rule["label"].as_str().unwrap_or(&found.id).to_owned();
            match self.standing(found) {
                Standing::Fail => tally.failed_checks.push(label),
                Standing::Person => tally.open_checks.push(label),
                Standing::Pass => (),
            }
        }
        tally
    }

    /// What a list shows of it.
    fn summary(&self, app: &App) -> Value {
        let tally = self.tally();
        let (verdict, _) = judge(&self.row.status, &tally);
        let title = app
            .catalog
            .models
            .get(&self.row.model)
            .and_then(|m| m.detail["summary"]["title"].as_str())
            .unwrap_or(&self.row.model);
        json!({"id":self.row.id,"model_id":self.row.model,"model_title":title,"status":self.row.status,"verdict":verdict,
            "live":{"version":self.row.live,"image":self.row.live_image},
            "candidate":{"version":self.row.candidate,"image":self.row.candidate_image},
            "started_by":self.row.owner,"reviewer":self.row.reviewer,
            "created_at":self.row.created,"finished_at":self.row.finished,
            "counts":{"saved_runs":self.report.as_ref().map_or(0,|r|r.days.len()),"results":tally.results,"matched":tally.matched,
                "changed":tally.changed,"failed":tally.failed,"expected":tally.expected,"problems":tally.problems,"unreviewed":tally.unreviewed},
            "sign_off":self.signed})
    }

    fn whole(&self, app: &App, user: &User) -> Value {
        let mut found = self.summary(app);
        let (_, blockers) = judge(&self.row.status, &self.tally());
        let context = &self.row.context;
        let days = self.report.as_ref().map(|r| &r.days);
        let dates: HashMap<i64, &str> = days
            .into_iter()
            .flatten()
            .map(|d| (d.run_id, d.as_of_date.as_str()))
            .collect();
        found["message"] = self.row.body["message"].clone();
        found["blockers"] = json!(blockers);
        found["can_review"] = json!(self.row.reviewer == user.0 && self.signed.is_none());
        found["tolerance"] = context["policy"]["tolerance"].clone();
        found["rules_from"] = context["rules_from"].clone();
        found["rules_differ"] = context["rules_differ"].clone();
        found["saved_runs"] = json!(days);
        if days.is_none() {
            found["saved_runs"] = json!([]);
        }
        found["checks"] = self
            .rules()
            .map(|(rule, found)| {
                json!({"id":found.id,"label":rule["label"],"help":rule["help"],"status":self.standing(found),
                    "asks":found.status==Standing::Person,"detail":found.detail,"answer":self.answers.get(&found.id)})
            })
            .collect();
        found["differences"] = self
            .report
            .iter()
            .flat_map(|r| &r.items)
            .map(|item| {
                let mut row = json!(item);
                row["as_of_date"] = json!(dates.get(&item.run_id));
                row["review"] = json!(self.reviews.get(&(item.run_id, item.portfolio_id.clone())));
                row
            })
            .collect();
        found["trials"] = json!(self.trials);
        found
    }
}

async fn open(app: &App, user: &User, id: i64) -> Reply<Check> {
    let mut db = app.db.acquire().await?;
    let row = find(&mut db, user, id, false).await?;
    Check::load(&mut db, row).await
}

async fn list(State(app): State<Shared>, Extension(user): Extension<User>) -> Reply<Json<Value>> {
    let mut db = app.db.acquire().await?;
    let rows: Vec<Row> = sqlx::query_as(&format!("{ROWS} ORDER BY r.id DESC LIMIT 100"))
        .bind(&user.0)
        .fetch_all(&mut *db)
        .await?;
    let mut items = vec![];
    for row in rows {
        items.push(Check::load(&mut db, row).await?.summary(&app));
    }
    let startable: Vec<&String> = app
        .catalog
        .models
        .iter()
        .filter(|(key, live)| {
            app.candidates.iter().any(|c| {
                c.models
                    .get(*key)
                    .is_some_and(|m| live.release_checks.is_some() || m.release_checks.is_some())
            })
        })
        .map(|(key, _)| key)
        .collect();
    Ok(Json(json!({ "items": items, "startable": startable })))
}

async fn read(
    State(app): State<Shared>,
    Extension(user): Extension<User>,
    Path(id): Path<i64>,
) -> Reply<Json<Value>> {
    Ok(Json(open(&app, &user, id).await?.whole(&app, &user)))
}

// Starting one.

#[derive(Deserialize)]
struct Asked {
    model_id: String,
}

async fn options(
    State(app): State<Shared>,
    Extension(user): Extension<User>,
    Query(asked): Query<Asked>,
) -> Reply<Json<Value>> {
    let model = app.catalog.models.get(&asked.model_id).ok_or(MISSING)?;
    let runs: Vec<Value> = sqlx::query_scalar(
        "SELECT json_build_object('id',id,'label',body::json->>'label','as_of_date',body::json->>'as_of_date',
         'portfolio_count',body::json->'portfolio_count','created_at',created)
         FROM runs WHERE owner=$1 AND model=$2 AND release=$3 AND kind='run' AND base_id IS NULL AND prefix IS NOT NULL
         AND status IN ('Completed','Partial','Rejected') ORDER BY id DESC LIMIT 200",
    )
    .bind(&user.0)
    .bind(&asked.model_id)
    .bind(&app.catalog.version)
    .fetch_all(&app.db)
    .await?;
    let rules = |m: &Model| m.release_checks.clone();
    let candidates: Vec<Value> = app
        .candidates
        .iter()
        .filter_map(|c| Some((c, c.models.get(&asked.model_id)?)))
        .filter(|(_, m)| rules(model).or(rules(m)).is_some())
        .map(|(c, _)| json!({"version":c.version,"image":c.image}))
        .collect();
    let first = app
        .candidates
        .iter()
        .find_map(|c| rules(c.models.get(&asked.model_id)?));
    let count = rules(model)
        .or(first)
        .and_then(|r| r["saved_runs"].as_u64())
        .unwrap_or(5);
    Ok(Json(json!({
        "live":{"version":app.catalog.version,"image":app.catalog.image},"candidates":candidates,
        "saved_runs":runs,"suggested_count":count,"reviewers":app.reviewers
    })))
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Start {
    model_id: String,
    candidate: String,
    run_ids: Vec<i64>,
    reviewer: String,
}

fn key_of(headers: &HeaderMap) -> Reply<&str> {
    headers
        .get("idempotency-key")
        .and_then(|s| s.to_str().ok())
        .filter(|s| !s.is_empty() && s.len() <= 128)
        .ok_or(Error(StatusCode::BAD_REQUEST, "Provide an Idempotency-Key"))
}

fn accepted(id: i64) -> Response {
    (StatusCode::ACCEPTED, Json(json!({ "id": id }))).into_response()
}

/// Queue a Job, or give back the one the same key and request already queued.
async fn enqueue(
    tx: &mut PgConnection,
    owner: &str,
    key: &str,
    request: &str,
    kind: &str,
) -> Reply<Option<i64>> {
    sqlx::query("SELECT pg_advisory_xact_lock(4288822)")
        .execute(&mut *tx)
        .await?;
    match sqlx::query_as::<_, (i64, bool)>(
        "SELECT id,request=$3 AND kind=$4 FROM runs WHERE owner=$1 AND idem=$2",
    )
    .bind(owner)
    .bind(key)
    .bind(request)
    .bind(kind)
    .fetch_optional(tx)
    .await?
    {
        Some((_, false)) => Err(Error(
            StatusCode::CONFLICT,
            "This key was used for a different request",
        )),
        found => Ok(found.map(|f| f.0)),
    }
}

async fn start(
    State(app): State<Shared>,
    Extension(user): Extension<User>,
    headers: HeaderMap,
    raw: String,
) -> Reply<Response> {
    let ask: Start = serde_json::from_str(&raw).map_err(|_| INVALID)?;
    let key = format!("release:{}", key_of(&headers)?);
    let live = app.catalog.models.get(&ask.model_id).ok_or(MISSING)?;
    let release = app
        .candidates
        .iter()
        .find(|c| c.version == ask.candidate)
        .ok_or(MISSING)?;
    let candidate = release.models.get(&ask.model_id).ok_or(MISSING)?;
    if !app.reviewers.contains(&ask.reviewer) {
        return Err(Error(
            StatusCode::UNPROCESSABLE_ENTITY,
            "Choose a reviewer from the list.",
        ));
    }
    if !jobs::pinned(&app.catalog.image) || !jobs::pinned(&release.image) {
        return Err(Error(
            StatusCode::CONFLICT,
            "Both versions must be pinned by image digest.",
        ));
    }
    if app.catalog.image == release.image {
        return Err(Error(
            StatusCode::CONFLICT,
            "The candidate is the image that is already live.",
        ));
    }
    let distinct: HashSet<i64> = ask.run_ids.iter().copied().collect();
    if ask.run_ids.is_empty() || ask.run_ids.len() > 30 || distinct.len() != ask.run_ids.len() {
        return Err(INVALID);
    }
    // The live release's rules win, so that a candidate cannot loosen what it is held to.
    let (rules_from, policy) = match (&live.release_checks, &candidate.release_checks) {
        (Some(rules), _) => ("live", rules),
        (None, Some(rules)) => ("candidate", rules),
        (None, None) => {
            return Err(Error(
                StatusCode::CONFLICT,
                "This model declares no release checks.",
            ));
        }
    };
    let mut tx = app.db.begin().await?;
    if let Some(id) = enqueue(&mut tx, &user.0, &key, &raw, "release_check").await? {
        return Ok(accepted(id));
    }
    api::capacity(&mut tx, &user.0).await?;
    // Saved runs stay the caller's own: nobody can put someone else's run in a check.
    let bases: Vec<Value> = sqlx::query_scalar(
        "SELECT json_build_object('run_id',id,'prefix',prefix,'snapshot_id',body::json->'snapshot_id',
         'as_of_date',body::json->'as_of_date','params',body::json->'params','portfolio_count',body::json->'portfolio_count')
         FROM runs WHERE id=ANY($1) AND owner=$2 AND model=$3 AND release=$4 AND kind='run' AND base_id IS NULL
         AND prefix IS NOT NULL AND status IN ('Completed','Partial','Rejected') ORDER BY body::json->>'as_of_date',id",
    )
    .bind(&ask.run_ids)
    .bind(&user.0)
    .bind(&ask.model_id)
    .bind(&app.catalog.version)
    .fetch_all(&mut *tx)
    .await?;
    if bases.len() != ask.run_ids.len() {
        return Err(Error(
            StatusCode::UNPROCESSABLE_ENTITY,
            "Choose saved runs of your own from the live version.",
        ));
    }
    let context = json!({"policy":policy,"rules_from":rules_from,"bases":bases,
        "rules_differ":candidate.release_checks.is_some() && candidate.release_checks != live.release_checks && live.release_checks.is_some()});
    let id = queue(
        &mut tx,
        &user.0,
        &key,
        &raw,
        &ask.model_id,
        &release.version,
        "release_check",
        None,
        context,
    )
    .await?;
    sqlx::query("INSERT INTO release_checks(run_id,reviewer,live,candidate) VALUES($1,$2,$3,$4)")
        .bind(id)
        .bind(&ask.reviewer)
        .bind(&app.catalog.version)
        .bind(&release.version)
        .execute(&mut *tx)
        .await?;
    tx.commit().await?;
    app.notify.notify_one();
    Ok(accepted(id))
}

#[allow(clippy::too_many_arguments)]
async fn queue(
    tx: &mut PgConnection,
    owner: &str,
    key: &str,
    request: &str,
    model: &str,
    release: &str,
    kind: &str,
    base: Option<i64>,
    context: Value,
) -> Reply<i64> {
    Ok(sqlx::query_scalar(
        "INSERT INTO runs(owner,idem,request,model,release,attempt,status,kind,base_id,context,body)
         VALUES($1,$2,$3,$4,$5,$6,'Queued',$7,$8,$9,'{\"message\":\"\"}') RETURNING id",
    )
    .bind(owner)
    .bind(key)
    .bind(request)
    .bind(model)
    .bind(release)
    .bind(uuid::Uuid::new_v4().simple().to_string())
    .bind(kind)
    .bind(base)
    .bind(context)
    .fetch_one(tx)
    .await?)
}

// Reading what the Job wrote. After `find` lets the caller in, files are read as the owner's.

async fn model(
    State(app): State<Shared>,
    Extension(user): Extension<User>,
    Path(id): Path<i64>,
) -> Reply<Response> {
    let check = open(&app, &user, id).await?;
    api::held(&app, &check.row.candidate, &check.row.model).await
}

async fn difference(
    State(app): State<Shared>,
    Extension(user): Extension<User>,
    Path((id, run, portfolio)): Path<(i64, i64, String)>,
) -> Reply<Json<Value>> {
    let check = open(&app, &user, id).await?;
    let name = format!("differences/{run}.json");
    let owner = User(check.row.owner);
    let _slot = app.reports.try_acquire().map_err(|_| api::BUSY)?;
    let data = reports::load(&app, &owner, id, &name).await?;
    Ok(Json(data.data.get(&portfolio).ok_or(MISSING)?.clone()))
}

fn base_of(check: &Row, run: i64) -> Reply<&Value> {
    check.context["bases"]
        .as_array()
        .into_iter()
        .flatten()
        .find(|b| b["run_id"] == run)
        .ok_or(MISSING)
}

/// What a trial can start from: a saved run's portfolios and params, and nothing else of it.
async fn saved_run(
    State(app): State<Shared>,
    Extension(user): Extension<User>,
    Path((id, run)): Path<(i64, i64)>,
) -> Reply<Json<Value>> {
    let check = open(&app, &user, id).await?;
    let base = base_of(&check.row, run)?;
    let portfolios = portfolios(&app, &check.row.owner, run).await?;
    Ok(Json(json!({
        "run_id":run,"as_of_date":base["as_of_date"],"params":base["params"],"portfolios":portfolios
    })))
}

async fn portfolios(app: &Shared, owner: &str, run: i64) -> Reply<Vec<Value>> {
    let _slot = app.reports.try_acquire().map_err(|_| api::BUSY)?;
    let data = reports::load(app, &User(owner.to_owned()), run, "portfolios.json").await?;
    Ok(data
        .data
        .as_array()
        .into_iter()
        .flatten()
        .map(|p| json!({"portfolio_id":p["portfolio_id"],"status":p["status"]}))
        .collect())
}

// Trying one.

#[derive(Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
struct Try {
    run_id: i64,
    portfolio_id: String,
    params: Box<RawValue>,
}

async fn try_it(
    State(app): State<Shared>,
    Extension(user): Extension<User>,
    Path(id): Path<i64>,
    headers: HeaderMap,
    raw: String,
) -> Reply<Response> {
    let ask: Try = serde_json::from_str(&raw).map_err(|_| INVALID)?;
    if !ask.params.get().starts_with('{') {
        return Err(INVALID);
    }
    // The Job belongs to the check's owner, so that this module stays the only way to read it.
    let key = format!("trial:{id}:{}:{}", user.0, key_of(&headers)?);
    let check = open(&app, &user, id).await?.row;
    let base = base_of(&check, ask.run_id)?.clone();
    if !portfolios(&app, &check.owner, ask.run_id)
        .await?
        .iter()
        .any(|p| p["portfolio_id"] == ask.portfolio_id)
    {
        return Err(MISSING);
    }
    let mut tx = app.db.begin().await?;
    find(&mut tx, &user, id, true).await?;
    if let Some(found) = enqueue(&mut tx, &check.owner, &key, &raw, "release_trial").await? {
        return Ok(accepted(found));
    }
    refuse_signed(&mut tx, id).await?;
    api::capacity(&mut tx, &check.owner).await?;
    let context = json!({"policy":check.context["policy"],"bases":[base],"by":user.0});
    let trial = queue(
        &mut tx,
        &check.owner,
        &key,
        &raw,
        &check.model,
        &check.candidate,
        "release_trial",
        Some(id),
        context,
    )
    .await?;
    tx.commit().await?;
    app.notify.notify_one();
    Ok(accepted(trial))
}

async fn trial(
    State(app): State<Shared>,
    Extension(user): Extension<User>,
    Path((id, trial)): Path<(i64, i64)>,
) -> Reply<Json<Value>> {
    let check = open(&app, &user, id).await?.row;
    let (mut found, status): (Value, String) = sqlx::query_as(
        "SELECT json_build_object('id',id,'status',status,'by',context->>'by','created_at',created,'run_id',request::json->'run_id',
         'portfolio_id',request::json->'portfolio_id','as_of_date',context->'bases'->0->'as_of_date',
         'message',coalesce(body::json->>'message',''),'error',body::json->'error','result',NULL),status
         FROM runs WHERE id=$1 AND base_id=$2 AND kind='release_trial'",
    )
    .bind(trial)
    .bind(id)
    .fetch_optional(&app.db)
    .await?
    .ok_or(MISSING)?;
    if status == "Completed" {
        found["result"] = reports::document(&app, &User(check.owner), trial, "trial.json").await?;
    }
    Ok(Json(found))
}

// Deciding. Each of these holds the check's row, so that nothing slips in beside a signature.

async fn refuse_signed(tx: &mut PgConnection, id: i64) -> Reply<()> {
    let signed: bool =
        sqlx::query_scalar("SELECT EXISTS(SELECT FROM release_signoffs WHERE check_id=$1)")
            .bind(id)
            .fetch_one(tx)
            .await?;
    if signed { Err(SIGNED) } else { Ok(()) }
}

async fn hold(tx: &mut PgConnection, user: &User, id: i64) -> Reply<Check> {
    let row = find(tx, user, id, true).await?;
    if row.reviewer != user.0 {
        return Err(NOT_REVIEWER);
    }
    refuse_signed(tx, id).await?;
    Check::load(tx, row).await
}

fn noted(note: &str) -> Reply<&str> {
    let note = note.trim();
    if note.is_empty() || note.chars().count() > 2000 {
        return Err(Error(
            StatusCode::UNPROCESSABLE_ENTITY,
            "Write a note of up to 2,000 characters.",
        ));
    }
    Ok(note)
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Place {
    run_id: i64,
    portfolio_id: String,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Review {
    items: Vec<Place>,
    decision: String,
    note: String,
}

async fn review(
    State(app): State<Shared>,
    Extension(user): Extension<User>,
    Path(id): Path<i64>,
    Json(ask): Json<Review>,
) -> Reply<Json<Value>> {
    let note = noted(&ask.note)?;
    if !matches!(ask.decision.as_str(), "expected" | "problem") || ask.items.is_empty() {
        return Err(INVALID);
    }
    let mut tx = app.db.begin().await?;
    let check = hold(&mut tx, &user, id).await?;
    let report = check.report.as_ref().ok_or(UNFINISHED)?;
    let known: HashSet<(i64, &str)> = report
        .items
        .iter()
        .map(|i| (i.run_id, i.portfolio_id.as_str()))
        .collect();
    for item in &ask.items {
        if !known.contains(&(item.run_id, item.portfolio_id.as_str())) {
            return Err(MISSING);
        }
    }
    let (runs, portfolios): (Vec<i64>, Vec<&str>) = ask
        .items
        .iter()
        .map(|i| (i.run_id, i.portfolio_id.as_str()))
        .unzip();
    sqlx::query(
        "INSERT INTO release_reviews(check_id,run_id,portfolio_id,decision,note,by)
         SELECT DISTINCT $1::bigint,r,p,$4,$5,$6 FROM unnest($2::bigint[],$3::text[]) AS t(r,p)
         ON CONFLICT(check_id,run_id,portfolio_id)
         DO UPDATE SET decision=EXCLUDED.decision,note=EXCLUDED.note,by=EXCLUDED.by,at=now()",
    )
    .bind(id)
    .bind(runs)
    .bind(portfolios)
    .bind(&ask.decision)
    .bind(note)
    .bind(&user.0)
    .execute(&mut *tx)
    .await?;
    settle(app.clone(), tx, &user, id).await
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Answer {
    check_id: String,
    decision: String,
    note: String,
}

async fn answer(
    State(app): State<Shared>,
    Extension(user): Extension<User>,
    Path(id): Path<i64>,
    Json(ask): Json<Answer>,
) -> Reply<Json<Value>> {
    let note = noted(&ask.note)?;
    if !matches!(ask.decision.as_str(), "pass" | "fail") {
        return Err(INVALID);
    }
    let mut tx = app.db.begin().await?;
    let check = hold(&mut tx, &user, id).await?;
    let found = check
        .report
        .as_ref()
        .ok_or(UNFINISHED)?
        .checks
        .iter()
        .find(|c| c.id == ask.check_id)
        .ok_or(MISSING)?;
    if found.status != Standing::Person {
        return Err(Error(
            StatusCode::CONFLICT,
            "This check was measured, so an answer cannot change it.",
        ));
    }
    sqlx::query(
        "INSERT INTO release_answers(check_id,rule_id,decision,note,by) VALUES($1,$2,$3,$4,$5)
         ON CONFLICT(check_id,rule_id)
         DO UPDATE SET decision=EXCLUDED.decision,note=EXCLUDED.note,by=EXCLUDED.by,at=now()",
    )
    .bind(id)
    .bind(&ask.check_id)
    .bind(&ask.decision)
    .bind(note)
    .bind(&user.0)
    .execute(&mut *tx)
    .await?;
    settle(app.clone(), tx, &user, id).await
}

/// Commit, and give back the check as it now stands.
async fn settle(
    app: Shared,
    tx: sqlx::Transaction<'_, sqlx::Postgres>,
    user: &User,
    id: i64,
) -> Reply<Json<Value>> {
    tx.commit().await?;
    Ok(Json(open(&app, user, id).await?.whole(&app, user)))
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Sign {
    note: String,
}

/// Write down the decision. Nothing reads this record to deploy anything.
async fn sign_off(
    State(app): State<Shared>,
    Extension(user): Extension<User>,
    Path(id): Path<i64>,
    Json(ask): Json<Sign>,
) -> Reply<Response> {
    let note = noted(&ask.note)?;
    let mut tx = app.db.begin().await?;
    let check = hold(&mut tx, &user, id).await?;
    let (verdict, blockers) = judge(&check.row.status, &check.tally());
    if verdict != Verdict::Ready {
        let detail = format!("This version cannot be signed off. {}", blockers.join(" "));
        return Ok((
            StatusCode::CONFLICT,
            [(header::CONTENT_TYPE, "application/problem+json")],
            json!({"type":"not-ready","title":"Not ready to sign","status":409,"detail":detail,"errors":[]}).to_string(),
        )
            .into_response());
    }
    let now = Utc::now();
    let mut record = check.whole(&app, &user);
    let fields = record.as_object_mut().ok_or(INVALID)?;
    for key in ["sign_off", "can_review", "blockers", "message", "status"] {
        fields.remove(key);
    }
    record["record_version"] = json!(1);
    record["signed_by"] = json!(user.0);
    record["signed_at"] = json!(now);
    record["note"] = json!(note);
    for (run, base) in record["saved_runs"]
        .as_array_mut()
        .into_iter()
        .flatten()
        .zip(check.row.context["bases"].as_array().into_iter().flatten())
    {
        run["snapshot_id"] = base["snapshot_id"].clone();
    }
    sqlx::query(
        "INSERT INTO release_signoffs(check_id,signed_by,signed_at,record,sha256)
         VALUES($1,$2,$3,$4,encode(sha256(convert_to($4,'UTF8')),'hex'))",
    )
    .bind(id)
    .bind(&user.0)
    .bind(now)
    .bind(record.to_string())
    .execute(&mut *tx)
    .await?;
    Ok(settle(app.clone(), tx, &user, id).await?.into_response())
}

/// The signed text, byte for byte, so that its digest can be checked.
async fn record(
    State(app): State<Shared>,
    Extension(user): Extension<User>,
    Path(id): Path<i64>,
) -> Reply<Response> {
    let mut db = app.db.acquire().await?;
    find(&mut db, &user, id, false).await?;
    let (text, digest): (String, String) =
        sqlx::query_as("SELECT record,sha256 FROM release_signoffs WHERE check_id=$1")
            .bind(id)
            .fetch_optional(&mut *db)
            .await?
            .ok_or(MISSING)?;
    Ok((
        [
            (header::CONTENT_TYPE, "application/json".to_owned()),
            (header::ETAG, format!("\"{digest}\"")),
            (
                header::CONTENT_DISPOSITION,
                format!("attachment; filename=release-check-{id}.json"),
            ),
        ],
        text,
    )
        .into_response())
}

#[cfg(test)]
mod tests {
    use super::*;

    fn reviewed() -> Tally {
        Tally {
            results: 25,
            matched: 18,
            changed: 7,
            expected: 7,
            ..Default::default()
        }
    }

    #[test]
    fn a_changed_result_is_not_a_failed_one() {
        assert_eq!(judge("Completed", &reviewed()), (Verdict::Ready, vec![]));
        let (verdict, blockers) = judge(
            "Completed",
            &Tally {
                expected: 4,
                unreviewed: 3,
                ..reviewed()
            },
        );
        assert_eq!(verdict, Verdict::NeedsReview);
        assert_eq!(blockers, ["3 differences not reviewed yet."]);
    }

    #[test]
    fn anything_wrong_or_open_stands_in_the_way() {
        let label = || vec!["A check".to_owned()];
        for (tally, verdict) in [
            (
                Tally {
                    open_checks: label(),
                    ..reviewed()
                },
                Verdict::NeedsReview,
            ),
            (
                Tally {
                    failed_checks: label(),
                    ..reviewed()
                },
                Verdict::NotReady,
            ),
            (
                Tally {
                    problems: 1,
                    expected: 6,
                    ..reviewed()
                },
                Verdict::NotReady,
            ),
            // Marking a failed solve as expected does not make it one.
            (
                Tally {
                    failed: 1,
                    changed: 6,
                    ..reviewed()
                },
                Verdict::NotReady,
            ),
            (Tally::default(), Verdict::NotReady),
        ] {
            let (found, blockers) = judge("Completed", &tally);
            assert_eq!(found, verdict, "{blockers:?}");
            assert!(!blockers.is_empty());
        }
        assert_eq!(judge("Running", &reviewed()).0, Verdict::Pending);
        assert_eq!(judge("Failed", &reviewed()).0, Verdict::NotReady);
    }

    fn context() -> Value {
        json!({"bases":[{"run_id":3,"portfolio_count":2}],"policy":{"checks":[
            {"id":"none","kind":"newly_rejected","over":"fail"},{"id":"reach","kind":"changed_share","over":"person"},{"id":"ask","kind":"question","over":"fail"}]}})
    }
    fn report() -> Value {
        json!({"days":[{"run_id":3,"as_of_date":"2026-10-16","portfolio_count":2,"matched_count":1,"error":null}],
            "items":[{"run_id":3,"portfolio_id":"a","outcome":"changed","before_status":"accepted","after_status":"accepted","headline":""}],
            "checks":[{"id":"none","status":"pass","measured":0.0,"detail":""},{"id":"reach","status":"person","measured":0.5,"detail":""},{"id":"ask","status":"person","measured":null,"detail":""}]})
    }
    fn holds(edit: impl FnOnce(&mut Value)) -> bool {
        let mut report = report();
        edit(&mut report);
        Report::deserialize(report)
            .unwrap()
            .check_against(&context())
            .is_ok()
    }

    #[test]
    fn a_report_accounts_for_every_run_portfolio_and_check() {
        assert!(holds(|_| ()));
        assert!(!holds(|r| r["days"] = json!([])));
        assert!(!holds(|r| r["items"] = json!([])));
        assert!(!holds(|r| r["days"][0]["matched_count"] = json!(2)));
        assert!(!holds(|r| r["items"][0]["run_id"] = json!(4)));
        assert!(!holds(|r| {
            let again = r["items"][0].clone();
            r["items"].as_array_mut().unwrap().push(again);
        }));
        assert!(!holds(|r| {
            r["checks"].as_array_mut().unwrap().remove(0);
        }));
        // The candidate cannot answer for a person, or turn a failure into a question.
        assert!(!holds(|r| r["checks"][2]["status"] = json!("pass")));
        assert!(!holds(|r| r["checks"][0]["status"] = json!("person")));
        assert!(holds(|r| r["checks"][0]["status"] = json!("fail")));
    }

    #[test]
    fn only_a_configured_user_can_be_a_reviewer() {
        let users = BTreeMap::from([("a".to_owned(), "x".to_owned())]);
        assert!(reviewers("", &users).unwrap().is_empty());
        assert!(reviewers("a", &users).unwrap().contains("a"));
        assert!(reviewers("a, b", &users).is_err());
        assert!(
            reviewers("anyone", &BTreeMap::new())
                .unwrap()
                .contains("demo")
        );
    }
}
