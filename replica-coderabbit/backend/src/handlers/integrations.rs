//! Integrations API handlers — matches Next.js /api/integrations contract

use axum::{
    extract::{Path, Query},
    http::StatusCode,
    routing::{delete, get, post, put},
    Json, Router,
};
use serde::Deserialize;
use uuid::Uuid;

use crate::{db, models::*};

pub fn integrations_routes() -> Router<()> {
    Router::new()
        .route("/integrations", get(list_integrations).post(create_integration))
        .route("/integrations/:id", get(get_integration).put(update_integration).delete(delete_integration))
}

#[derive(Debug, Deserialize)]
pub struct ListIntegrationsQuery {
    pub org_id: Option<String>,
    pub repo_id: Option<String>,
}

async fn list_integrations(

    Query(query): Query<ListIntegrationsQuery>,
) -> Result<Json<ApiResponse<Vec<Integration>>>, StatusCode> {
    let pool = crate::db::connect(&std::env::var("DATABASE_URL").unwrap())
        .await
        .map_err(|_| StatusCode::INTERNAL_SERVER_ERROR)?;

    let org_id = Uuid::parse_str(&query.org_id.ok_or(StatusCode::BAD_REQUEST)?)
        .map_err(|_| StatusCode::BAD_REQUEST)?;
    let repo_id = query.repo_id.as_ref().and_then(|s| Uuid::parse_str(s).ok());

    let items = db::list_integrations(&pool, org_id, repo_id).await
        .map_err(|_| StatusCode::INTERNAL_SERVER_ERROR)?;

    Ok(Json(ApiResponse::ok(items)))
}

#[derive(Debug, Deserialize)]
pub struct CreateIntegrationRequest {
    pub org_id: String,
    #[serde(default)]
    pub repo_id: Option<String>,
    pub platform: IntegrationPlatform,
    pub webhook_url: String,
    pub channel: String,
    #[serde(default = "default_true")]
    pub notify_on_review: bool,
    #[serde(default = "default_true")]
    pub notify_on_finding: bool,
    #[serde(default = "default_true")]
    pub notify_on_ci_failure: bool,
}

async fn create_integration(

    Json(payload): Json<CreateIntegrationRequest>,
) -> Result<Json<ApiResponse<Integration>>, StatusCode> {
    let pool = crate::db::connect(&std::env::var("DATABASE_URL").unwrap())
        .await
        .map_err(|_| StatusCode::INTERNAL_SERVER_ERROR)?;

    let org_id = Uuid::parse_str(&payload.org_id).map_err(|_| StatusCode::BAD_REQUEST)?;
    let repo_id = payload.repo_id.as_ref().and_then(|s| Uuid::parse_str(s).ok());

    let integration = db::create_integration(
        &pool,
        org_id,
        repo_id,
        payload.platform,
        &payload.webhook_url,
        &payload.channel,
        payload.notify_on_review,
        payload.notify_on_finding,
        payload.notify_on_ci_failure,
    ).await.map_err(|_| StatusCode::INTERNAL_SERVER_ERROR)?;

    Ok(Json(ApiResponse::ok(integration)))
}

async fn get_integration(

    Path(id): Path<String>,
) -> Result<Json<ApiResponse<Integration>>, StatusCode> {
    let pool = crate::db::connect(&std::env::var("DATABASE_URL").unwrap())
        .await
        .map_err(|_| StatusCode::INTERNAL_SERVER_ERROR)?;

    let integration_id = Uuid::parse_str(&id).map_err(|_| StatusCode::BAD_REQUEST)?;
    let integration = db::get_integration(&pool, &integration_id).await
        .map_err(|_| StatusCode::INTERNAL_SERVER_ERROR)?
        .ok_or(StatusCode::NOT_FOUND)?;

    Ok(Json(ApiResponse::ok(integration)))
}

#[derive(Debug, Deserialize)]
pub struct UpdateIntegrationRequest {
    #[serde(default)]
    pub webhook_url: Option<String>,
    #[serde(default)]
    pub channel: Option<String>,
    #[serde(default)]
    pub status: Option<IntegrationStatus>,
    #[serde(default)]
    pub notify_on_review: Option<bool>,
    #[serde(default)]
    pub notify_on_finding: Option<bool>,
    #[serde(default)]
    pub notify_on_ci_failure: Option<bool>,
}

async fn update_integration(

    Path(id): Path<String>,
    Json(payload): Json<UpdateIntegrationRequest>,
) -> Result<Json<ApiResponse<Integration>>, StatusCode> {
    let pool = crate::db::connect(&std::env::var("DATABASE_URL").unwrap())
        .await
        .map_err(|_| StatusCode::INTERNAL_SERVER_ERROR)?;

    let integration_id = Uuid::parse_str(&id).map_err(|_| StatusCode::BAD_REQUEST)?;

    let integration = db::update_integration(
        &pool,
        &integration_id,
        payload.webhook_url.as_deref(),
        payload.channel.as_deref(),
        payload.status,
        payload.notify_on_review,
        payload.notify_on_finding,
        payload.notify_on_ci_failure,
    ).await.map_err(|_| StatusCode::INTERNAL_SERVER_ERROR)?
    .ok_or(StatusCode::NOT_FOUND)?;

    Ok(Json(ApiResponse::ok(integration)))
}

async fn delete_integration(

    Path(id): Path<String>,
) -> Result<StatusCode, StatusCode> {
    let pool = crate::db::connect(&std::env::var("DATABASE_URL").unwrap())
        .await
        .map_err(|_| StatusCode::INTERNAL_SERVER_ERROR)?;

    let integration_id = Uuid::parse_str(&id).map_err(|_| StatusCode::BAD_REQUEST)?;
    let deleted = db::delete_integration(&pool, &integration_id).await
        .map_err(|_| StatusCode::INTERNAL_SERVER_ERROR)?;

    if deleted {
        Ok(StatusCode::NO_CONTENT)
    } else {
        Err(StatusCode::NOT_FOUND)
    }
}

fn default_true() -> bool { true }
