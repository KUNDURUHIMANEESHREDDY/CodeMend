//! Pull Request API handlers — matches Next.js /api/prs contract

use axum::{
    extract::{Path, Query},
    http::StatusCode,
    routing::{get, post, put},
    Json, Router,
};
use serde::Deserialize;
use uuid::Uuid;

use crate::{db, models::*};

pub fn prs_routes() -> Router<()> {
    Router::new()
        .route("/prs", get(list_prs).post(create_pr))
        .route("/prs/:id", get(get_pr).put(update_pr))
}

#[derive(Debug, Deserialize)]
pub struct ListPrsQuery {
    pub repo_id: Option<String>,
    pub status: Option<String>,
}

async fn list_prs(

    Query(query): Query<ListPrsQuery>,
) -> Result<Json<ApiResponse<Vec<PullRequest>>>, StatusCode> {
    let pool = crate::db::connect(&std::env::var("DATABASE_URL").unwrap())
        .await
        .map_err(|_| StatusCode::INTERNAL_SERVER_ERROR)?;

    let repo_id = query.repo_id.as_ref().and_then(|s| Uuid::parse_str(s).ok());
    let status = query.status.as_ref().and_then(|s| match s.as_str() {
        "open" => Some(PRStatus::Open),
        "closed" => Some(PRStatus::Closed),
        "merged" => Some(PRStatus::Merged),
        "draft" => Some(PRStatus::Draft),
        _ => None,
    });

    let prs = db::list_pull_requests(&pool, repo_id, status).await
        .map_err(|_| StatusCode::INTERNAL_SERVER_ERROR)?;

    Ok(Json(ApiResponse::ok(prs)))
}

#[derive(Debug, Deserialize)]
pub struct CreatePrRequest {
    pub repo_id: String,
    pub platform_pr_number: i32,
    pub title: String,
    #[serde(default)]
    pub description: Option<String>,
    pub author_login: String,
    #[serde(default)]
    pub author_avatar_url: Option<String>,
    pub base_branch: String,
    pub head_branch: String,
    pub head_sha: String,
    #[serde(default = "default_open")]
    pub status: PRStatus,
}

async fn create_pr(

    Json(payload): Json<CreatePrRequest>,
) -> Result<Json<ApiResponse<PullRequest>>, StatusCode> {
    let pool = crate::db::connect(&std::env::var("DATABASE_URL").unwrap())
        .await
        .map_err(|_| StatusCode::INTERNAL_SERVER_ERROR)?;

    let repo_id = Uuid::parse_str(&payload.repo_id).map_err(|_| StatusCode::BAD_REQUEST)?;

    let pr = db::create_pull_request(
        &pool,
        repo_id,
        payload.platform_pr_number,
        &payload.title,
        payload.description.as_deref(),
        &payload.author_login,
        payload.author_avatar_url.as_deref(),
        &payload.base_branch,
        &payload.head_branch,
        &payload.head_sha,
        payload.status,
    ).await.map_err(|_| StatusCode::INTERNAL_SERVER_ERROR)?;

    Ok(Json(ApiResponse::ok(pr)))
}

async fn get_pr(

    Path(id): Path<String>,
) -> Result<Json<ApiResponse<PullRequest>>, StatusCode> {
    let pool = crate::db::connect(&std::env::var("DATABASE_URL").unwrap())
        .await
        .map_err(|_| StatusCode::INTERNAL_SERVER_ERROR)?;

    let pr_id = Uuid::parse_str(&id).map_err(|_| StatusCode::BAD_REQUEST)?;
    let pr = db::get_pull_request(&pool, &pr_id).await
        .map_err(|_| StatusCode::INTERNAL_SERVER_ERROR)?
        .ok_or(StatusCode::NOT_FOUND)?;

    Ok(Json(ApiResponse::ok(pr)))
}

#[derive(Debug, Deserialize)]
pub struct UpdatePrRequest {
    #[serde(default)]
    pub title: Option<String>,
    #[serde(default)]
    pub description: Option<String>,
    #[serde(default)]
    pub author_login: Option<String>,
    #[serde(default)]
    pub head_sha: Option<String>,
    #[serde(default)]
    pub base_branch: Option<String>,
    #[serde(default)]
    pub head_branch: Option<String>,
    #[serde(default)]
    pub status: Option<PRStatus>,
    #[serde(default)]
    pub merged_at: Option<String>,
    #[serde(default)]
    pub review_verdict: Option<ReviewVerdict>,
}

async fn update_pr(

    Path(id): Path<String>,
    Json(payload): Json<UpdatePrRequest>,
) -> Result<Json<ApiResponse<PullRequest>>, StatusCode> {
    let pool = crate::db::connect(&std::env::var("DATABASE_URL").unwrap())
        .await
        .map_err(|_| StatusCode::INTERNAL_SERVER_ERROR)?;

    let pr_id = Uuid::parse_str(&id).map_err(|_| StatusCode::BAD_REQUEST)?;
    let merged_at = payload.merged_at.as_deref().and_then(|s| chrono::DateTime::parse_from_rfc3339(s).ok()).map(|dt| dt.with_timezone(&chrono::Utc));

    let pr = db::update_pull_request(
        &pool,
        &pr_id,
        payload.title.as_deref(),
        payload.description.as_deref(),
        payload.author_login.as_deref(),
        payload.head_sha.as_deref(),
        payload.base_branch.as_deref(),
        payload.head_branch.as_deref(),
        payload.status,
        merged_at,
        payload.review_verdict,
    ).await.map_err(|_| StatusCode::INTERNAL_SERVER_ERROR)?
    .ok_or(StatusCode::NOT_FOUND)?;

    Ok(Json(ApiResponse::ok(pr)))
}

fn default_open() -> PRStatus { PRStatus::Open }
