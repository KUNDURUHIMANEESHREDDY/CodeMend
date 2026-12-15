//! Post Merge Actions API handlers — matches Next.js /api/post-merge-actions contract

use axum::{
    extract::{Path, Query},
    http::StatusCode,
    routing::{delete, get, post, put},
    Json, Router,
};
use serde::Deserialize;
use uuid::Uuid;

use crate::{db, models::*};

pub fn post_merge_actions_routes() -> Router<()> {
    Router::new()
        .route("/post-merge-actions", get(list_post_merge_actions).post(create_post_merge_action))
        .route("/post-merge-actions/:id", get(get_post_merge_action).put(update_post_merge_action).delete(delete_post_merge_action))
}

#[derive(Debug, Deserialize)]
pub struct ListPostMergeActionsQuery {
    pub org_id: Option<String>,
    pub repo_id: Option<String>,
}

async fn list_post_merge_actions(

    Query(query): Query<ListPostMergeActionsQuery>,
) -> Result<Json<ApiResponse<Vec<PostMergeAction>>>, StatusCode> {
    let pool = crate::db::connect(&std::env::var("DATABASE_URL").unwrap())
        .await
        .map_err(|_| StatusCode::INTERNAL_SERVER_ERROR)?;

    let org_id = Uuid::parse_str(&query.org_id.ok_or(StatusCode::BAD_REQUEST)?)
        .map_err(|_| StatusCode::BAD_REQUEST)?;
    let repo_id = query.repo_id.as_ref().and_then(|s| Uuid::parse_str(s).ok());

    let items = db::list_post_merge_actions(&pool, org_id, repo_id).await
        .map_err(|_| StatusCode::INTERNAL_SERVER_ERROR)?;

    Ok(Json(ApiResponse::ok(items)))
}

#[derive(Debug, Deserialize)]
pub struct CreatePostMergeActionRequest {
    pub org_id: String,
    #[serde(default)]
    pub repo_id: Option<String>,
    pub name: String,
    #[serde(rename = "type")]
    pub action_type: PostMergeActionType,
    #[serde(default = "default_true")]
    pub enabled: bool,
    #[serde(default)]
    pub config: serde_json::Value,
}

async fn create_post_merge_action(

    Json(payload): Json<CreatePostMergeActionRequest>,
) -> Result<Json<ApiResponse<PostMergeAction>>, StatusCode> {
    let pool = crate::db::connect(&std::env::var("DATABASE_URL").unwrap())
        .await
        .map_err(|_| StatusCode::INTERNAL_SERVER_ERROR)?;

    let org_id = Uuid::parse_str(&payload.org_id).map_err(|_| StatusCode::BAD_REQUEST)?;
    let repo_id = payload.repo_id.as_ref().and_then(|s| Uuid::parse_str(s).ok());

    let action = db::create_post_merge_action(
        &pool,
        org_id,
        repo_id,
        &payload.name,
        payload.action_type,
        payload.enabled,
        payload.config,
    ).await.map_err(|_| StatusCode::INTERNAL_SERVER_ERROR)?;

    Ok(Json(ApiResponse::ok(action)))
}

async fn get_post_merge_action(

    Path(id): Path<String>,
) -> Result<Json<ApiResponse<PostMergeAction>>, StatusCode> {
    let pool = crate::db::connect(&std::env::var("DATABASE_URL").unwrap())
        .await
        .map_err(|_| StatusCode::INTERNAL_SERVER_ERROR)?;

    let action_id = Uuid::parse_str(&id).map_err(|_| StatusCode::BAD_REQUEST)?;
    let action = db::get_post_merge_action(&pool, &action_id).await
        .map_err(|_| StatusCode::INTERNAL_SERVER_ERROR)?
        .ok_or(StatusCode::NOT_FOUND)?;

    Ok(Json(ApiResponse::ok(action)))
}

#[derive(Debug, Deserialize)]
pub struct UpdatePostMergeActionRequest {
    #[serde(default)]
    pub name: Option<String>,
    #[serde(default)]
    #[serde(rename = "type")]
    pub action_type: Option<PostMergeActionType>,
    #[serde(default)]
    pub enabled: Option<bool>,
    #[serde(default)]
    pub config: Option<serde_json::Value>,
}

async fn update_post_merge_action(

    Path(id): Path<String>,
    Json(payload): Json<UpdatePostMergeActionRequest>,
) -> Result<Json<ApiResponse<PostMergeAction>>, StatusCode> {
    let pool = crate::db::connect(&std::env::var("DATABASE_URL").unwrap())
        .await
        .map_err(|_| StatusCode::INTERNAL_SERVER_ERROR)?;

    let action_id = Uuid::parse_str(&id).map_err(|_| StatusCode::BAD_REQUEST)?;

    let action = db::update_post_merge_action(
        &pool,
        &action_id,
        payload.name.as_deref(),
        payload.action_type,
        payload.enabled,
        payload.config,
    ).await.map_err(|_| StatusCode::INTERNAL_SERVER_ERROR)?
    .ok_or(StatusCode::NOT_FOUND)?;

    Ok(Json(ApiResponse::ok(action)))
}

async fn delete_post_merge_action(

    Path(id): Path<String>,
) -> Result<StatusCode, StatusCode> {
    let pool = crate::db::connect(&std::env::var("DATABASE_URL").unwrap())
        .await
        .map_err(|_| StatusCode::INTERNAL_SERVER_ERROR)?;

    let action_id = Uuid::parse_str(&id).map_err(|_| StatusCode::BAD_REQUEST)?;
    let deleted = db::delete_post_merge_action(&pool, &action_id).await
        .map_err(|_| StatusCode::INTERNAL_SERVER_ERROR)?;

    if deleted {
        Ok(StatusCode::NO_CONTENT)
    } else {
        Err(StatusCode::NOT_FOUND)
    }
}

fn default_true() -> bool { true }
