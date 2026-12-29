//! Read-only projections published by the Job. The cache only holds immutable,
//! owner-scoped data. Renew the small order overlay on every blotter request.
use crate::{
    api::{BUSY, Error, INVALID, MISSING, Reply, User},
    *,
};
use axum::{
    Extension, Json,
    extract::{Path, Query, State},
    http::StatusCode,
    response::{IntoResponse, Response},
};
use std::{cmp::Ordering, collections::HashMap};

#[derive(Clone, Copy)]
enum Report {
    Portfolios,
    Proposals,
    ProposalsCsv,
    Comparison,
}

pub fn router() -> Router<Shared> {
    Router::new()
        .route(
            "/api/runs/{id}/portfolios",
            get(list).layer(Extension(Report::Portfolios)),
        )
        .route("/api/runs/{id}/state-before/{portfolio}", get(state))
        .route("/api/runs/{id}/snapshot", get(snapshot))
        .route(
            "/api/runs/{id}/proposals",
            get(list).layer(Extension(Report::Proposals)),
        )
        .route(
            "/api/runs/{id}/proposals.csv",
            get(list).layer(Extension(Report::ProposalsCsv)),
        )
}
const BAD_FILE: Error = Error(StatusCode::INTERNAL_SERVER_ERROR, "Invalid report file");
pub struct Document {
    data: Value,
    weight: u32,
}
pub type Documents = Cache<(String, i64, &'static str), Arc<Document>>;
pub fn cache() -> Documents {
    Cache::builder()
        .max_capacity(48 << 20)
        .time_to_live(Duration::from_secs(300))
        .weigher(|_, v: &Arc<Document>| v.weight)
        .build()
}
async fn load(app: &Shared, u: &User, id: i64, name: &'static str) -> Reply<Arc<Document>> {
    let key = (u.0.clone(), id, name);
    app.documents
        .try_get_with(key, async {
            let res = artifacts::file(
                State(app.clone()),
                Extension(u.clone()),
                Path((id, name.into())),
            )
            .await?;
            let bytes = axum::body::to_bytes(res.into_body(), 32 << 20)
                .await
                .map_err(|_| {
                    Error(
                        StatusCode::PAYLOAD_TOO_LARGE,
                        "Use the downloadable artifact for large reports",
                    )
                })?;
            tokio::task::spawn_blocking(move || {
                let data = serde_json::from_slice(&bytes).map_err(|_| BAD_FILE)?;
                Ok::<_, Error>(Arc::new(Document {
                    data,
                    weight: bytes.len() as u32 * 6 + 256,
                }))
            })
            .await
            .map_err(|_| BAD_FILE)?
        })
        .await
        .map_err(|e| Error(e.0, e.1))
}
pub async fn document(app: &Shared, u: &User, id: i64, name: &'static str) -> Reply<Value> {
    let _slot = app.reports.try_acquire().map_err(|_| BUSY)?;
    Ok(load(app, u, id, name).await?.data.clone())
}
async fn snapshot(
    State(app): State<Shared>,
    Extension(u): Extension<User>,
    Path(id): Path<i64>,
) -> Reply<Json<Value>> {
    let mut doc = document(&app, &u, id, "snapshot.json").await?;
    doc["run"] =
        sqlx::query_scalar("SELECT body::json FROM runs WHERE owner=$1 AND id=$2 AND kind='run'")
            .bind(&u.0)
            .bind(id)
            .fetch_optional(&app.db)
            .await?
            .ok_or(MISSING)?;
    Ok(Json(doc))
}
async fn state(
    State(app): State<Shared>,
    Extension(u): Extension<User>,
    Path((id, key)): Path<(i64, String)>,
) -> Reply<Json<Value>> {
    let _slot = app.reports.try_acquire().map_err(|_| BUSY)?;
    let data = load(&app, &u, id, "states.json").await?;
    Ok(Json(data.data.get(&key).ok_or(MISSING)?.clone()))
}

#[derive(Deserialize, Default)]
pub struct Filters {
    pub base_run_id: Option<i64>,
    pub compare_run_id: Option<i64>,
    pub kind: Option<String>,
    change_type: Option<String>,
    portfolio_id: Option<String>,
    side: Option<String>,
    status: Option<String>,
    order_state: Option<String>,
    search: Option<String>,
    sort: Option<String>,
    limit: Option<usize>,
    offset: Option<usize>,
}
type Overlay = HashMap<String, HashMap<String, (i64, i64, bool)>>;
async fn orders(app: &App, u: &User, id: i64) -> Reply<Overlay> {
    let mut overlay = Overlay::new();
    let rows = sqlx::query_as::<_, (String, String, i64, i64, bool)>(
        "SELECT DISTINCT ON (ticket->>'portfolio_id', ticket->>'proposal_id')
            ticket->>'portfolio_id', ticket->>'proposal_id', p.id,
            (ticket->>'face_usd')::bigint, cancelled_at IS NULL
         FROM paper_orders p JOIN runs r ON r.id = p.run_id
         WHERE r.owner = $1 AND p.run_id = $2
         ORDER BY 1, 2, p.id DESC",
    )
    .bind(&u.0)
    .bind(id)
    .fetch_all(&app.db)
    .await?;
    for (pid, proposal, oid, face, active) in rows {
        overlay
            .entry(pid)
            .or_default()
            .insert(proposal, (oid, face, active));
    }
    Ok(overlay)
}
fn ticket<'a>(overlay: &'a Overlay, row: &Value) -> Option<&'a (i64, i64, bool)> {
    overlay
        .get(row["portfolio_id"].as_str()?)?
        .get(row["proposal_id"].as_str()?)
}
fn field<'a>(row: &'a Value, key: &str) -> &'a Value {
    row.get(key)
        .or_else(|| row["metrics"].get(key))
        .or_else(|| row["extra"].get(key))
        .unwrap_or(&Value::Null)
}
fn compare(l: &Value, r: &Value, desc: bool) -> Ordering {
    if l.is_null() || r.is_null() {
        return l.is_null().cmp(&r.is_null());
    }
    let ord = match (l.as_f64(), r.as_f64()) {
        (Some(left), Some(right)) => left.total_cmp(&right),
        _ => l.as_str().cmp(&r.as_str()),
    };
    if desc { ord.reverse() } else { ord }
}
fn select_rows<'a>(
    rows: &'a [Value],
    f: &Filters,
    orders: Option<&Overlay>,
) -> Reply<Vec<&'a Value>> {
    let search = f.search.as_deref().unwrap_or("").trim().to_lowercase();
    let mut matched = vec![];
    for row in rows {
        if [
            ("portfolio_id", &f.portfolio_id),
            ("status", &f.status),
            ("side", &f.side),
        ]
        .iter()
        .any(|(k, v)| v.as_ref().is_some_and(|s| s != "all" && row[*k] != *s))
        {
            continue;
        }
        match f.change_type.as_deref() {
            None | Some("all") => (),
            Some("changed") if row["change_type"] != "unchanged" => (),
            Some(kind) if row["change_type"] == kind => (),
            _ => continue,
        }
        if !search.is_empty()
            && !row["_search"].as_str().map_or_else(
                || {
                    if row.get("reasons").is_some() {
                        ["portfolio_id", "reasons"]
                            .iter()
                            .any(|key| row[*key].to_string().to_lowercase().contains(&search))
                    } else {
                        row.to_string().to_lowercase().contains(&search)
                    }
                },
                |s| s.contains(&search),
            )
        {
            continue;
        }
        if let Some(overlay) = orders {
            let ordered = ticket(overlay, row).is_some_and(|t| t.2);
            match f.order_state.as_deref().unwrap_or("all") {
                "ordered" if !ordered => continue,
                "unordered" if ordered => continue,
                "all" | "ordered" | "unordered" => (),
                _ => return Err(INVALID),
            }
        }
        matched.push(row);
    }
    if let Some(sort) = &f.sort {
        let key = sort.trim_start_matches('-');
        let desc = sort.starts_with('-');
        matched.sort_by(|a, b| compare(field(a, key), field(b, key), desc));
    }
    Ok(matched)
}

fn page(total: usize, matched: Vec<&Value>, f: &Filters, orders: Option<&Overlay>) -> Reply<Value> {
    let limit = f.limit.unwrap_or(100).clamp(1, 500);
    let offset = f.offset.unwrap_or_default();
    let mut result =
        json!({"limit":limit,"offset":offset,"total_count":total,"filtered_count":matched.len()});
    if orders.is_some() {
        let (mut buy, mut sell, mut cost, mut net) = (0i64, 0i64, 0.0, 0.0);
        for row in &matched {
            buy += row["_buy"].as_i64().ok_or(BAD_FILE)?;
            sell += row["_sell"].as_i64().ok_or(BAD_FILE)?;
            cost += row["cost_usd"].as_f64().ok_or(BAD_FILE)?;
            net += row["_net"].as_f64().ok_or(BAD_FILE)?;
        }
        result["buy_face_usd"] = json!(buy);
        result["sell_face_usd"] = json!(sell);
        result["gross_face_usd"] = json!(buy + sell);
        result["est_cost_usd"] = json!(cost);
        result["est_net_usd"] = json!(net);
    }
    let mut items = vec![];
    for original in matched.into_iter().skip(offset).take(limit) {
        let row = if let Some(overlay) = orders {
            with_order(original, overlay)?
        } else {
            original.clone()
        };
        items.push(row);
    }
    result["items"] = Value::Array(items);
    Ok(result)
}

fn with_order(original: &Value, overlay: &Overlay) -> Reply<Value> {
    let mut row = original.clone();
    row.as_object_mut()
        .ok_or(BAD_FILE)?
        .retain(|key, _| !key.starts_with('_'));
    if let Some(&(id, face, active)) = ticket(overlay, original) {
        row["order_status"] = json!(if active { "Active" } else { "Cancelled" });
        if active {
            row["active_order_id"] = json!(id);
            row["ordered_face_usd"] = json!(face);
        }
    }
    Ok(row)
}

fn quoted(text: &mut String, s: &str) {
    text.push('"');
    if s.trim_start().starts_with(['=', '+', '-', '@']) {
        text.push('\'')
    }
    text.push_str(&s.replace('"', "\"\""));
    text.push('"');
}

// Copy a single row at a time for the live overlay. The model supplies extra columns.
fn csv_text(rows: &[Value], matched: Vec<&Value>, overlay: &Overlay) -> Reply<String> {
    use std::fmt::Write;
    let mut keys = vec![
        "portfolio_id",
        "proposal_id",
        "side",
        "bond_id",
        "issuer_name",
        "face_usd",
        "limit_price",
        "cost_usd",
        "net_money_usd",
        "active_order_id",
        "order_status",
        "ordered_face_usd",
    ];
    let mut text = keys.join(",");
    if let Some(extra) = rows.first().and_then(|row| row["extra"].as_object()) {
        for key in extra.keys() {
            text.push(',');
            quoted(&mut text, key);
            keys.push(key);
        }
    }
    text.push_str("\r\n");
    for original in matched {
        let row = with_order(original, overlay)?;
        for (i, key) in keys.iter().enumerate() {
            if i > 0 {
                text.push(',')
            }
            let value = field(&row, key);
            if let Some(s) = value.as_str() {
                quoted(&mut text, s)
            } else if !value.is_null() {
                write!(&mut text, "{value}").unwrap()
            }
        }
        text.push_str("\r\n");
    }
    Ok(text)
}

fn download(text: String) -> Reply<Response> {
    Ok((
        [
            ("content-type", "text/csv; charset=utf-8"),
            ("content-disposition", "attachment; filename=proposals.csv"),
        ],
        text,
    )
        .into_response())
}

async fn list(
    State(app): State<Shared>,
    Extension(user): Extension<User>,
    Extension(report): Extension<Report>,
    Path(id): Path<i64>,
    Query(filters): Query<Filters>,
) -> Reply<Response> {
    respond(&app, &user, id, filters, report).await
}

pub async fn comparison(app: &Shared, user: &User, id: i64, filters: Filters) -> Reply<Response> {
    respond(app, user, id, filters, Report::Comparison).await
}

async fn respond(
    app: &Shared,
    user: &User,
    id: i64,
    f: Filters,
    report: Report,
) -> Reply<Response> {
    let slot = app.reports.clone().try_acquire_owned().map_err(|_| BUSY)?;
    let name = match report {
        Report::Portfolios => "portfolios.json",
        Report::Proposals | Report::ProposalsCsv => "proposals.json",
        Report::Comparison => "comparison.json",
    };
    let doc = load(app, user, id, name).await?;
    let overlay = match report {
        Report::Proposals | Report::ProposalsCsv => Some(orders(app, user, id).await?),
        _ => None,
    };
    tokio::task::spawn_blocking(move || {
        let _permit = slot;
        let rows = match report {
            Report::Comparison => &doc.data["trade_diffs"]["items"],
            _ => &doc.data,
        }
        .as_array()
        .ok_or(BAD_FILE)?;
        let matched = select_rows(rows, &f, overlay.as_ref())?;
        if let (Report::ProposalsCsv, Some(orders)) = (report, &overlay) {
            return download(csv_text(rows, matched, orders)?);
        }
        let mut data = page(rows.len(), matched, &f, overlay.as_ref())?;
        if matches!(report, Report::Comparison) {
            let mut result: serde_json::Map<_, _> = doc
                .data
                .as_object()
                .ok_or(BAD_FILE)?
                .iter()
                .filter(|(k, _)| k.as_str() != "trade_diffs")
                .map(|(k, v)| (k.clone(), v.clone()))
                .collect();
            result.insert("trade_diffs".into(), data);
            data = Value::Object(result);
        }
        Ok(Json(data).into_response())
    })
    .await
    .map_err(|_| BAD_FILE)?
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn export_preserves_model_columns_and_escapes_formula_text() {
        let row = json!({"portfolio_id":"a","proposal_id":"=1+2","extra":{"custom":"a,\"b"}});
        let text = csv_text(std::slice::from_ref(&row), vec![&row], &Overlay::new()).unwrap();
        assert!(text.contains("\"custom\"\r\n"));
        assert!(text.contains("\"'=1+2\""));
        assert!(text.contains("\"a,\"\"b\""));
    }
    #[test]
    fn changed_includes_added_removed_and_modified_trades() {
        let rows =
            ["added", "removed", "modified", "unchanged"].map(|kind| json!({"change_type":kind}));
        let query = Filters {
            change_type: Some("changed".into()),
            ..Default::default()
        };
        assert_eq!(
            select_rows(&rows, &query, None).unwrap(),
            [&rows[0], &rows[1], &rows[2]]
        );
    }
    #[test]
    fn pages_sort_before_slicing_and_keep_missing_values_last() {
        let rows = [
            json!({"metrics":{}}),
            json!({"metrics":{"x":2}}),
            json!({"metrics":{"x":8}}),
        ];
        let q = Filters {
            sort: Some("-x".into()),
            limit: Some(1),
            ..Default::default()
        };
        let matched = select_rows(&rows, &q, None).unwrap();
        let out = page(rows.len(), matched, &q, None).unwrap();
        assert_eq!(out["filtered_count"], 3);
        assert_eq!(out["items"][0]["metrics"]["x"], 8);
    }
}
