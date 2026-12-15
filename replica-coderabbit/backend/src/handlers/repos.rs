//! Repository API handlers — matches Next.js /api/repos contract

use axum::{
    extract::Query,
    http::StatusCode,
    routing::{get, post},
    Json, Router,
};
use serde::Deserialize;
use uuid::Uuid;

use crate::{
    db,
    models::*,
};

pub fn repos_routes() -> Router<()> {
    Router::new()
        .route("/repos", get(list_repos).post(create_repo))
        .route("/repos/:id/settings", get(get_repo_settings).post(update_repo_settings))
}

#[derive(Debug, Deserialize)]
pub struct ListReposQuery {
    pub org_id: Option<String>,
}

async fn list_repos(

    Query(query): Query<ListReposQuery>,
) -> Result<Json<ApiResponse<Vec<Repository>>>, StatusCode> {
    let pool = crate::db::connect(&std::env::var("DATABASE_URL").unwrap())
        .await
        .map_err(|_| StatusCode::INTERNAL_SERVER_ERROR)?;

    let org_id = query.org_id.as_ref().and_then(|s| Uuid::parse_str(s).ok());
    let repos = db::list_repositories(&pool, org_id).await
        .map_err(|_| StatusCode::INTERNAL_SERVER_ERROR)?;

    Ok(Json(ApiResponse::ok(repos)))
}

#[derive(Debug, Deserialize)]
pub struct CreateRepoRequest {
    pub org_id: String,
    pub installation_id: String,
    pub repo_owner: String,
    pub repo_name: String,
    #[serde(default)]
    pub platform: String,
    #[serde(default)]
    pub auto_review: bool,
    #[serde(default)]
    pub review_profile: ConfigProfile,
    #[serde(default)]
    pub config_source: String,
}

async fn create_repo(

    Json(payload): Json<CreateRepoRequest>,
) -> Result<Json<ApiResponse<Repository>>, StatusCode> {
    let pool = crate::db::connect(&std::env::var("DATABASE_URL").unwrap())
        .await
        .map_err(|_| StatusCode::INTERNAL_SERVER_ERROR)?;

    let org_id = Uuid::parse_str(&payload.org_id).map_err(|_| StatusCode::BAD_REQUEST)?;

    // Check for existing repo
    if let Some(_existing) = db::get_repository_by_owner_name(&pool, &payload.repo_owner, &payload.repo_name).await
        .map_err(|_| StatusCode::INTERNAL_SERVER_ERROR)?
    {
        return Err(StatusCode::CONFLICT);
    }

    let repo = db::create_repository(
        &pool,
        org_id,
        &payload.installation_id,
        &payload.repo_owner,
        &payload.repo_name,
        &payload.platform,
        payload.auto_review,
        payload.review_profile,
        &payload.config_source,
    ).await.map_err(|_| StatusCode::INTERNAL_SERVER_ERROR)?;

    Ok(Json(ApiResponse::ok(repo)))
}

async fn get_repo_settings(

    axum::extract::Path(id): axum::extract::Path<String>,
) -> Result<Json<ApiResponse<Repository>>, StatusCode> {
    let pool = crate::db::connect(&std::env::var("DATABASE_URL").unwrap())
        .await
        .map_err(|_| StatusCode::INTERNAL_SERVER_ERROR)?;

    let repo_id = Uuid::parse_str(&id).map_err(|_| StatusCode::BAD_REQUEST)?;
    let repo = db::get_repository(&pool, &repo_id).await
        .map_err(|_| StatusCode::INTERNAL_SERVER_ERROR)?
        .ok_or(StatusCode::NOT_FOUND)?;

    Ok(Json(ApiResponse::ok(repo)))
}

async fn update_repo_settings(

    axum::extract::Path(id): axum::extract::Path<String>,
    Json(payload): Json<serde_json::Value>,
) -> Result<Json<ApiResponse<Repository>>, StatusCode> {
    let pool = crate::db::connect(&std::env::var("DATABASE_URL").unwrap())
        .await
        .map_err(|_| StatusCode::INTERNAL_SERVER_ERROR)?;

    let repo_id = Uuid::parse_str(&id).map_err(|_| StatusCode::BAD_REQUEST)?;

    let auto_review = payload.get("auto_review").and_then(|v| v.as_bool());
    let review_profile = payload.get("review_profile")
        .and_then(|v| v.as_str())
        .and_then(|s| match s {
            "quiet" => Some(ConfigProfile::Quiet),
            "chill" => Some(ConfigProfile::Chill),
            "assertive" => Some(ConfigProfile::Assertive),
            _ => None,
        });

    let repo = db::update_repository(&pool, &repo_id, auto_review, review_profile).await
        .map_err(|_| StatusCode::INTERNAL_SERVER_ERROR)?
        .ok_or(StatusCode::NOT_FOUND)?;

    Ok(Json(ApiResponse::ok(repo)))
}
