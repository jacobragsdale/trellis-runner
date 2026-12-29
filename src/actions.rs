//! Comparisons and paper tickets use the same queue and immutable releases as model runs.
//! No Job has credentials to update the ledger. Publication and the receipt commit together.
use crate::{
    api::{Error, INVALID, MISSING, Reply, User},
    *,
};
use axum::{
    Extension, Json,
    extract::{Path, Query, State},
    http::StatusCode,
    response::{IntoResponse, Response},
    routing::post,
};
use sqlx::{Postgres, Transaction};

const CONFLICT: Error = Error(
    StatusCode::CONFLICT,
    "Orders or inputs changed. Refresh before submitting again.",
);

pub fn router() -> Router<Shared> {
    Router::new()
        .route("/api/orders", get(orders).post(submit))
        .route("/api/orders/from-filter", post(filtered))
        .route("/api/orders/{id}/cancel", post(cancel))
        .route("/api/orders/cancel-batch", post(cancel_batch))
        .route("/api/diffs", get(diff).post(prepare))
        .route("/api/diffs/analysis", get(analysis))
}

#[derive(sqlx::FromRow)]
struct Input {
    model: String,
    release: String,
    body: Value,
    prefix: String,
    ledger_revision: i64,
}
async fn input(tx: &mut Transaction<'_, Postgres>, owner: &str, id: i64) -> Reply<Input> {
    sqlx::query_as("SELECT model,release,body::json,prefix,ledger_revision FROM runs WHERE owner=$1 AND id=$2 AND kind='run' AND prefix IS NOT NULL AND status IN ('Completed','Partial','Rejected') FOR SHARE")
        .bind(owner).bind(id).fetch_optional(&mut **tx).await?.ok_or(MISSING)
}

pub async fn watch_orders(url: String, cache: Cache<(String, i64), Bytes>) {
    loop {
        let result: Result<()> = async {
            let mut listener = sqlx::postgres::PgListener::connect(&url).await?;
            listener.listen("trellis_orders").await?;
            cache.invalidate_all();
            while let Some(event) = listener.try_recv().await? {
                if let Ok(key) = serde_json::from_str::<(String, i64)>(event.payload()) {
                    cache.invalidate(&key).await;
                }
            }
            Ok(())
        }
        .await;
        cache.invalidate_all();
        if let Err(error) = result {
            tracing::warn!(%error,"reconnecting order invalidations");
        }
        tokio::time::sleep(Duration::from_secs(1)).await;
    }
}

fn pair(base: i64, compare: i64) -> String {
    format!("diff:{base}:{compare}")
}
async fn enqueue(
    app: &App,
    owner: &str,
    raw: Value,
    compare: Option<i64>,
    filtered: bool,
) -> Reply<(i64, bool)> {
    let base = raw["run_id"].as_i64().ok_or(INVALID)?;
    let (kind, key) = match compare {
        Some(right) => ("comparison", pair(base, right)),
        None => (
            "paper",
            format!(
                "paper:{}",
                raw["idempotency_key"]
                    .as_str()
                    .map_or_else(|| uuid::Uuid::new_v4().to_string(), String::from)
            ),
        ),
    };
    if key.len() > 256 {
        return Err(INVALID);
    }
    let mut tx = app.db.begin().await?;
    sqlx::query("SELECT pg_advisory_xact_lock(4288822)")
        .execute(&mut *tx)
        .await?;
    let request = raw.to_string();
    if let Some((id,same))=sqlx::query_as::<_,(i64,bool)>("SELECT id,kind=$3 AND request=$4 AND (context->>'filtered')::bool=$5 FROM runs WHERE owner=$1 AND idem=$2")
        .bind(owner).bind(&key).bind(kind).bind(&request).bind(filtered).fetch_optional(&mut *tx).await?{
        if !same {return Err(CONFLICT)}
        return Ok((id,true))
    }
    api::capacity(&mut tx, owner).await?;
    let left = input(&mut tx, owner, base).await?;
    if left.release != app.catalog.version {
        return Err(Error(
            StatusCode::CONFLICT,
            "Run this model on the current release first.",
        ));
    }
    let mut context = json!({"base":left.body,"revision":left.ledger_revision,"filtered":filtered});
    let mut compare_path = None;
    if let Some(right) = compare {
        let other = input(&mut tx, owner, right).await?;
        if other.model != left.model || other.release != left.release {
            return Err(INVALID);
        }
        context["compare"] = other.body;
        compare_path = Some(other.prefix);
    } else {
        context["occupied"]=sqlx::query_scalar("SELECT COALESCE(jsonb_agg(jsonb_build_array(ticket->>'portfolio_id',ticket->>'proposal_id')),'[]') FROM paper_orders WHERE run_id=$1 AND cancelled_at IS NULL").bind(base).fetch_one(&mut *tx).await?;
    }
    let id=sqlx::query_scalar("INSERT INTO runs(owner,idem,request,model,release,attempt,status,base_path,kind,base_id,compare_path,context)
        VALUES($1,$2,$3,$4,$5,$6,'Queued',$7,$8,$9,$10,$11) RETURNING id")
        .bind(owner).bind(key).bind(request).bind(left.model).bind(left.release).bind(uuid::Uuid::new_v4().simple().to_string())
        .bind(left.prefix).bind(kind).bind(base).bind(compare_path).bind(context).fetch_one(&mut *tx).await?;
    tx.commit().await?;
    app.notify.notify_one();
    Ok((id, false))
}

// Keep the UI's request/receipt contract. No connection is held during a wait.
// A transport retry with the same key observes the same durable operation.
async fn wait(app: &Shared, user: &User, id: i64) -> Reply<Result<Value, Response>> {
    for _ in 0..240 {
        if let Some((status,body,refusal))=sqlx::query_as::<_,(String,Value,bool)>("SELECT status,body::json,files ? 'refusal.json' FROM runs WHERE id=$1 AND owner=$2 AND finished IS NOT NULL")
            .bind(id).bind(&user.0).fetch_optional(&app.db).await? {
            if status=="Completed"{return Ok(Ok(body))}
            if refusal{
                let problem=reports::document(app,user,id,"refusal.json").await?;
                let status=match problem["status"].as_u64(){Some(409)=>StatusCode::CONFLICT,_=>StatusCode::UNPROCESSABLE_ENTITY};
                return Ok(Err((status,[("content-type","application/problem+json")],problem.to_string()).into_response()))
            }
            return Err(if body["error"]["code"]=="invalid_params"{INVALID}else if body["error"].is_null(){CONFLICT}else{Error(StatusCode::INTERNAL_SERVER_ERROR,"Model action failed")})
        }
        tokio::time::sleep(Duration::from_millis(500)).await;
    }
    Err(Error(
        StatusCode::GATEWAY_TIMEOUT,
        "Still queued or running. Retry with the same key.",
    ))
}

async fn submit(
    State(a): State<Shared>,
    Extension(u): Extension<User>,
    Json(data): Json<Value>,
) -> Reply<Response> {
    place(a, u, data, false).await
}
async fn filtered(
    State(a): State<Shared>,
    Extension(u): Extension<User>,
    Json(data): Json<Value>,
) -> Reply<Response> {
    place(a, u, data, true).await
}
async fn place(app: Shared, u: User, raw: Value, filtered: bool) -> Reply<Response> {
    let (id, replay) = enqueue(&app, &u.0, raw, None, filtered).await?;
    match wait(&app, &u, id).await? {
        Ok(mut body) => {
            let base = body["receipt"]["run_id"].as_i64().ok_or(INVALID)?;
            app.terminal.invalidate(&(u.0, base)).await;
            body["receipt"]["idempotent_replay"] = json!(replay);
            Ok((StatusCode::CREATED, Json(body["receipt"].take())).into_response())
        }
        Err(r) => Ok(r),
    }
}

#[derive(Deserialize)]
struct Ticket<'a> {
    #[serde(borrow)]
    portfolio_id: std::borrow::Cow<'a, str>,
    #[serde(borrow)]
    proposal_id: std::borrow::Cow<'a, str>,
    face_usd: i64,
    cents: i64,
}

pub fn check_batch(raw: &str) -> Result<()> {
    let batch: Vec<Ticket> = serde_json::from_str(raw)?;
    ensure!(
        !batch.is_empty() && batch.len() <= 10000,
        "invalid batch length"
    );
    let mut keys = std::collections::HashSet::new();
    for row in batch {
        ensure!(
            row.face_usd > 0
                && row.cents != i64::MIN
                && keys.insert((row.portfolio_id, row.proposal_id)),
            "invalid or duplicate ticket"
        );
    }
    Ok(())
}

async fn refresh(tx: &mut Transaction<'_, Postgres>, base: i64) -> Result<(), sqlx::Error> {
    sqlx::query("UPDATE runs SET ledger_revision=ledger_revision+1,
        body=jsonb_set(body::jsonb,'{active_order_count}',to_jsonb(n))::text,
        summary=jsonb_set(summary::jsonb,'{active_order_count}',to_jsonb(n))::text
        FROM (SELECT count(*) AS n FROM paper_orders WHERE run_id=$1 AND cancelled_at IS NULL) AS total WHERE id=$1
        RETURNING pg_notify('trellis_orders',json_build_array(owner,id)::text)")
        .bind(base).execute(&mut **tx).await?;
    Ok(())
}

pub async fn record(
    tx: &mut Transaction<'_, Postgres>,
    base: i64,
    id: i64,
    batch: &str,
    context: &Value,
) -> Result<Option<Value>> {
    let revision: i64 =
        sqlx::query_scalar("SELECT ledger_revision FROM runs WHERE id=$1 FOR UPDATE")
            .bind(base)
            .fetch_one(&mut **tx)
            .await?;
    if context["revision"] != revision {
        return Ok(None);
    }
    let receipt=sqlx::query_scalar("WITH placed AS (
        INSERT INTO paper_orders(run_id,batch_id,ticket)
        SELECT $1,$2,t FROM jsonb_array_elements($3::text::jsonb) t RETURNING id,ticket)
        SELECT jsonb_build_object('batch_id',$2::bigint,'run_id',$1::bigint,'order_ids',jsonb_agg(id ORDER BY id),
          'ticket_count',count(*),'gross_face_usd',sum((ticket->>'face_usd')::bigint),
          'est_net_usd',sum((ticket->>'cents')::bigint)/100.0,'idempotent_replay',false) FROM placed")
        .bind(base).bind(id).bind(batch).fetch_one(&mut **tx).await?;
    refresh(tx, base).await?;
    Ok(Some(receipt))
}

#[derive(Deserialize)]
struct Cancellation {
    order_ids: Vec<i64>,
}
async fn cancel(a: State<Shared>, u: Extension<User>, Path(id): Path<i64>) -> Reply<Json<Value>> {
    cancel_batch(
        a,
        u,
        Json(Cancellation {
            order_ids: vec![id],
        }),
    )
    .await
}
async fn cancel_batch(
    State(a): State<Shared>,
    Extension(User(owner)): Extension<User>,
    Json(c): Json<Cancellation>,
) -> Reply<Json<Value>> {
    let ids = c.order_ids;
    if ids.is_empty() || ids.len() > 10000 {
        return Err(INVALID);
    }
    let mut tx = a.db.begin().await?;
    let bases:Vec<i64>=sqlx::query_scalar("SELECT id FROM runs WHERE owner=$1 AND id IN (SELECT run_id FROM paper_orders WHERE id=ANY($2)) ORDER BY id FOR UPDATE")
        .bind(&owner).bind(&ids).fetch_all(&mut *tx).await?;
    let changed=sqlx::query("UPDATE paper_orders SET cancelled_at=now() WHERE run_id=ANY($1) AND id=ANY($2) AND cancelled_at IS NULL")
        .bind(&bases).bind(&ids).execute(&mut *tx).await?.rows_affected();
    if changed != ids.len() as u64 {
        return Err(CONFLICT);
    }
    for base in &bases {
        refresh(&mut tx, *base).await?
    }
    tx.commit().await?;
    for base in bases {
        a.terminal.invalidate(&(owner.clone(), base)).await;
    }
    Ok(Json(json!({"order_ids":ids,"cancelled_count":changed})))
}

#[derive(Deserialize)]
struct Orders {
    run_id: Option<i64>,
    model_id: Option<String>,
    status: Option<String>,
    side: Option<String>,
    search: Option<String>,
    limit: Option<u32>,
    offset: Option<u32>,
}
async fn orders(
    State(a): State<Shared>,
    Extension(User(owner)): Extension<User>,
    Query(q): Query<Orders>,
) -> Reply<Json<Value>> {
    let limit = i64::from(q.limit.unwrap_or(50).clamp(1, 500));
    let offset = i64::from(q.offset.unwrap_or_default());
    let page=sqlx::query_scalar("WITH matching AS (
        SELECT p.*,r.model,r.summary::json->>'code' AS code,
        CASE WHEN cancelled_at IS NULL THEN 'Active' ELSE 'Cancelled' END AS status
        FROM paper_orders p JOIN runs r ON r.id=p.run_id
        WHERE r.owner=$1 AND ($2::bigint IS NULL OR run_id=$2) AND ($3::text IS NULL OR model=$3)
        AND ($4::text IS NULL OR ticket->>'side'=$4)
        AND ($5::text IS NULL OR strpos(lower(concat_ws(' ',ticket->>'portfolio_id',ticket->>'proposal_id',ticket->>'bond_id',ticket->>'issuer_name',r.summary::json->>'code')),lower($5))>0)),
        filtered AS (SELECT * FROM matching WHERE $6::text IS NULL OR status=$6),
        page AS (SELECT * FROM filtered ORDER BY id DESC LIMIT $7 OFFSET $8)
        SELECT jsonb_build_object('total_count',(SELECT count(*) FROM paper_orders p JOIN runs r ON p.run_id=r.id WHERE r.owner=$1),
        'filtered_count',(SELECT count(*) FROM filtered),'limit',$7::bigint,'offset',$8::bigint,
        'items',coalesce((SELECT jsonb_agg((ticket-'checks'-'cents')||jsonb_build_object('id',id,'model_id',model,'run_code',code,'batch_id',batch_id,
        'run_id',run_id,'submitted_at',submitted_at,'cancelled_at',cancelled_at,'status',status) ORDER BY id DESC) FROM page),'[]'),
        'active_count',count(*) FILTER(WHERE cancelled_at IS NULL),'cancelled_count',count(*) FILTER(WHERE cancelled_at IS NOT NULL),
        'active_gross_face_usd',coalesce(sum((ticket->>'face_usd')::bigint) FILTER(WHERE cancelled_at IS NULL),0),
        'active_est_net_usd',coalesce(sum((ticket->>'cents')::bigint) FILTER(WHERE cancelled_at IS NULL),0)/100.0) FROM matching")
        .bind(owner).bind(q.run_id).bind(q.model_id).bind(q.side).bind(q.search).bind(q.status).bind(limit).bind(offset).fetch_one(&a.db).await?;
    Ok(Json(page))
}

type Diff = reports::Filters;
async fn lookup(a: &App, u: &User, q: &Diff) -> Reply<i64> {
    sqlx::query_scalar("SELECT id FROM runs WHERE owner=$1 AND kind='comparison' AND idem=$2 AND status='Completed'")
        .bind(&u.0).bind(pair(q.base_run_id.ok_or(INVALID)?,q.compare_run_id.ok_or(INVALID)?)).fetch_optional(&a.db).await?.ok_or(MISSING)
}
async fn analysis(a: State<Shared>, u: Extension<User>, Query(q): Query<Diff>) -> Reply<Response> {
    let id = lookup(&a, &u, &q).await?;
    artifacts::analysis(a, u, Path((id, q.kind.ok_or(INVALID)?))).await
}
async fn prepare(
    State(a): State<Shared>,
    Extension(u): Extension<User>,
    Query(q): Query<Diff>,
) -> Reply<Response> {
    let (id, _) = enqueue(
        &a,
        &u.0,
        json!({"run_id":q.base_run_id}),
        Some(q.compare_run_id.ok_or(INVALID)?),
        false,
    )
    .await?;
    if let Err(res) = wait(&a, &u, id).await? {
        return Ok(res);
    }
    reports::comparison(&a, &u, id, q).await
}
async fn diff(
    State(a): State<Shared>,
    Extension(u): Extension<User>,
    Query(q): Query<Diff>,
) -> Reply<Response> {
    let id = lookup(&a, &u, &q).await?;
    reports::comparison(&a, &u, id, q).await
}

#[cfg(test)]
mod tests {
    #[test]
    fn ledger_rejects_duplicate_or_malformed_tickets() {
        let row = r#"{"portfolio_id":"a","proposal_id":"b","face_usd":10,"cents":-100}"#;
        assert!(super::check_batch(&format!("[{row}]")).is_ok());
        assert!(super::check_batch(&format!("[{row},{row}]")).is_err());
        assert!(super::check_batch("[]").is_err());
    }
}
