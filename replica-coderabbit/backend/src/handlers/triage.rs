//! Triage and Dashboard API handlers — matches Next.js /api/triage and /api/dashboard/metrics contracts

use axum::{
    extract::{Path, Query},
    http::StatusCode,
    routing::{get, post, put},
    Json, Router,
};
use serde::Deserialize;
use uuid::Uuid;

use crate::{db, models::*};

pub fn triage_routes() -> Router<()> {
    Router::new()
        .route("/triage", get(list_triage).post(create_triage_item))
        .route("/triage/:id", put(update_triage_item_route))
        .route("/dashboard/metrics", get(dashboard_metrics))
}

#[derive(Debug, Deserialize)]
pub struct ListTriageQuery {
    pub column: Option<String>,
    pub repo_id: Option<String>,
}

async fn list_triage(

    Query(query): Query<ListTriageQuery>,
) -> Result<Json<ApiResponse<Vec<TriageItem>>>, StatusCode> {
    let pool = crate::db::connect(&std::env::var("DATABASE_URL").unwrap())
        .await
        .map_err(|_| StatusCode::INTERNAL_SERVER_ERROR)?;

    let column = query.column.as_ref().and_then(|s| match s.as_str() {
        "backlog" => Some(TriageColumn::Backlog),
        "in_review" => Some(TriageColumn::InReview),
        "approved" => Some(TriageColumn::Approved),
        "merged" => Some(TriageColumn::Merged),
        "safe_to_close" => Some(TriageColumn::SafeToClose),
        _ => None,
    });
    let repo_id = query.repo_id.as_ref().and_then(|s| Uuid::parse_str(s).ok());

    let items = db::list_triage_items(&pool, column, repo_id).await
        .map_err(|_| StatusCode::INTERNAL_SERVER_ERROR)?;

    Ok(Json(ApiResponse::ok(items)))
}

#[derive(Debug, Deserialize)]
pub struct CreateTriageItemRequest {
    pub pr_id: String,
    pub priority_score: f64,
    pub value_score: f64,
    pub risk_score: f64,
    pub effort_score: f64,
    #[serde(default)]
    pub overlap_flag: bool,
    #[serde(default)]
    pub staleness_flag: bool,
    #[serde(default)]
    pub skip_bot_comments: bool,
    #[serde(default)]
    pub suggested_reviewer_id: Option<String>,
    #[serde(default = "default_backlog")]
    pub column: TriageColumn,
}

async fn create_triage_item(

    Json(payload): Json<CreateTriageItemRequest>,
) -> Result<Json<ApiResponse<TriageItem>>, StatusCode> {
    let pool = crate::db::connect(&std::env::var("DATABASE_URL").unwrap())
        .await
        .map_err(|_| StatusCode::INTERNAL_SERVER_ERROR)?;

    let pr_id = Uuid::parse_str(&payload.pr_id).map_err(|_| StatusCode::BAD_REQUEST)?;
    let suggested_reviewer_id = payload.suggested_reviewer_id.as_ref().and_then(|s| Uuid::parse_str(s).ok());

    let id = Uuid::new_v4();
    let now = chrono::Utc::now();

    let triage_item = sqlx::query_as::<_, TriageItem>(
        r#"
        INSERT INTO triage_items (id, pr_id, priority_score, value_score, risk_score, effort_score, overlap_flag, staleness_flag, skip_bot_comments, suggested_reviewer_id, column, created_at, updated_at)
        VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11, $12, $12)
        RETURNING *
        "#,
    )
    .bind(id)
    .bind(pr_id)
    .bind(payload.priority_score)
    .bind(payload.value_score)
    .bind(payload.risk_score)
    .bind(payload.effort_score)
    .bind(payload.overlap_flag)
    .bind(payload.staleness_flag)
    .bind(payload.skip_bot_comments)
    .bind(suggested_reviewer_id)
    .bind(payload.column)
    .bind(now)
    .fetch_one(&pool)
    .await
    .map_err(|_| StatusCode::INTERNAL_SERVER_ERROR)?;

    Ok(Json(ApiResponse::ok(triage_item)))
}

async fn update_triage_item_route(

    Path(id): Path<String>,
    Json(payload): Json<serde_json::Value>,
) -> Result<Json<ApiResponse<TriageItem>>, StatusCode> {
    let pool = crate::db::connect(&std::env::var("DATABASE_URL").unwrap())
        .await
        .map_err(|_| StatusCode::INTERNAL_SERVER_ERROR)?;

    let triage_id = Uuid::parse_str(&id).map_err(|_| StatusCode::BAD_REQUEST)?;

    let column = payload.get("column").and_then(|v| v.as_str()).and_then(|s| match s {
        "backlog" => Some(TriageColumn::Backlog),
        "in_review" => Some(TriageColumn::InReview),
        "approved" => Some(TriageColumn::Approved),
        "merged" => Some(TriageColumn::Merged),
        "safe_to_close" => Some(TriageColumn::SafeToClose),
        _ => None,
    });
    let skip_bot_comments = payload.get("skip_bot_comments").and_then(|v| v.as_bool());

    let item = db::update_triage_item(&pool, &triage_id, column, skip_bot_comments).await
        .map_err(|_| StatusCode::INTERNAL_SERVER_ERROR)?
        .ok_or(StatusCode::NOT_FOUND)?;

    Ok(Json(ApiResponse::ok(item)))
}

async fn dashboard_metrics(

    Query(query): Query<DashboardMetricsQuery>,
) -> Result<Json<ApiResponse<DashboardMetrics>>, StatusCode> {
    let pool = crate::db::connect(&std::env::var("DATABASE_URL").unwrap())
        .await
        .map_err(|_| StatusCode::INTERNAL_SERVER_ERROR)?;

    let org_id = query.org_id.as_ref().and_then(|s| Uuid::parse_str(s).ok());
    let repo_id = query.repo_id.as_ref().and_then(|s| Uuid::parse_str(s).ok());

    let metrics = db::get_dashboard_metrics(&pool, org_id, repo_id).await
        .map_err(|_| StatusCode::INTERNAL_SERVER_ERROR)?;

    Ok(Json(ApiResponse::ok(metrics)))
}

#[derive(Debug, Deserialize)]
pub struct DashboardMetricsQuery {
    pub org_id: Option<String>,
    pub repo_id: Option<String>,
}

fn default_backlog() -> TriageColumn { TriageColumn::Backlog }
