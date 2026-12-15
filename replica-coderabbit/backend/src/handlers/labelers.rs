//! Labelers API handlers — matches Next.js /api/labelers contract

use axum::{
    extract::{Path, Query},
    http::StatusCode,
    routing::{delete, get, post, put},
    Json, Router,
};
use serde::Deserialize;
use uuid::Uuid;

use crate::{db, models::*};

pub fn labelers_routes() -> Router<()> {
    Router::new()
        .route("/labelers", get(list_labelers).post(create_labeler))
        .route("/labelers/:id", get(get_labeler).put(update_labeler).delete(delete_labeler))
}

#[derive(Debug, Deserialize)]
pub struct ListLabelersQuery {
    pub org_id: Option<String>,
    pub repo_id: Option<String>,
}

async fn list_labelers(

    Query(query): Query<ListLabelersQuery>,
) -> Result<Json<ApiResponse<Vec<Labeler>>>, StatusCode> {
    let pool = crate::db::connect(&std::env::var("DATABASE_URL").unwrap())
        .await
        .map_err(|_| StatusCode::INTERNAL_SERVER_ERROR)?;

    let org_id = Uuid::parse_str(&query.org_id.ok_or(StatusCode::BAD_REQUEST)?)
        .map_err(|_| StatusCode::BAD_REQUEST)?;
    let repo_id = query.repo_id.as_ref().and_then(|s| Uuid::parse_str(s).ok());

    let items = db::list_labelers(&pool, org_id, repo_id).await
        .map_err(|_| StatusCode::INTERNAL_SERVER_ERROR)?;

    Ok(Json(ApiResponse::ok(items)))
}

#[derive(Debug, Deserialize)]
pub struct CreateLabelerRequest {
    pub org_id: String,
    #[serde(default)]
    pub repo_id: Option<String>,
    pub name: String,
    pub color: String,
    #[serde(default = "default_true")]
    pub auto_apply: bool,
    #[serde(default = "default_true")]
    pub enabled: bool,
    pub rules: Vec<LabelerRuleInput>,
}

#[derive(Debug, Deserialize)]
pub struct LabelerRuleInput {
    pub pattern: String,
    pub match_on: LabelerMatchOn,
    pub action: String, // "add" | "remove"
}

async fn create_labeler(

    Json(payload): Json<CreateLabelerRequest>,
) -> Result<Json<ApiResponse<Labeler>>, StatusCode> {
    let pool = crate::db::connect(&std::env::var("DATABASE_URL").unwrap())
        .await
        .map_err(|_| StatusCode::INTERNAL_SERVER_ERROR)?;

    let org_id = Uuid::parse_str(&payload.org_id).map_err(|_| StatusCode::BAD_REQUEST)?;
    let repo_id = payload.repo_id.as_ref().and_then(|s| Uuid::parse_str(s).ok());

    let rules = payload.rules.into_iter().map(|r| LabelerRule {
        pattern: r.pattern,
        match_on: r.match_on,
        action: r.action,
    }).collect();

    let labeler = db::create_labeler(
        &pool,
        org_id,
        repo_id,
        &payload.name,
        &payload.color,
        payload.auto_apply,
        payload.enabled,
        rules,
    ).await.map_err(|_| StatusCode::INTERNAL_SERVER_ERROR)?;

    Ok(Json(ApiResponse::ok(labeler)))
}

async fn get_labeler(

    Path(id): Path<String>,
) -> Result<Json<ApiResponse<Labeler>>, StatusCode> {
    let pool = crate::db::connect(&std::env::var("DATABASE_URL").unwrap())
        .await
        .map_err(|_| StatusCode::INTERNAL_SERVER_ERROR)?;

    let labeler_id = Uuid::parse_str(&id).map_err(|_| StatusCode::BAD_REQUEST)?;
    let labeler = db::get_labeler(&pool, &labeler_id).await
        .map_err(|_| StatusCode::INTERNAL_SERVER_ERROR)?
        .ok_or(StatusCode::NOT_FOUND)?;

    Ok(Json(ApiResponse::ok(labeler)))
}

#[derive(Debug, Deserialize)]
pub struct UpdateLabelerRequest {
    #[serde(default)]
    pub name: Option<String>,
    #[serde(default)]
    pub color: Option<String>,
    #[serde(default)]
    pub auto_apply: Option<bool>,
    #[serde(default)]
    pub enabled: Option<bool>,
    #[serde(default)]
    pub rules: Option<Vec<LabelerRuleInput>>,
}

async fn update_labeler(

    Path(id): Path<String>,
    Json(payload): Json<UpdateLabelerRequest>,
) -> Result<Json<ApiResponse<Labeler>>, StatusCode> {
    let pool = crate::db::connect(&std::env::var("DATABASE_URL").unwrap())
        .await
        .map_err(|_| StatusCode::INTERNAL_SERVER_ERROR)?;

    let labeler_id = Uuid::parse_str(&id).map_err(|_| StatusCode::BAD_REQUEST)?;

    let rules: Option<Vec<LabelerRule>> = payload.rules.map(|rs| rs.into_iter().map(|r| LabelerRule {
        pattern: r.pattern,
        match_on: r.match_on,
        action: r.action,
    }).collect());

    let labeler = db::update_labeler(
        &pool,
        &labeler_id,
        payload.name.as_deref(),
        payload.color.as_deref(),
        payload.auto_apply,
        payload.enabled,
        rules.as_deref(),
    ).await.map_err(|_| StatusCode::INTERNAL_SERVER_ERROR)?
    .ok_or(StatusCode::NOT_FOUND)?;

    Ok(Json(ApiResponse::ok(labeler)))
}

async fn delete_labeler(

    Path(id): Path<String>,
) -> Result<StatusCode, StatusCode> {
    let pool = crate::db::connect(&std::env::var("DATABASE_URL").unwrap())
        .await
        .map_err(|_| StatusCode::INTERNAL_SERVER_ERROR)?;

    let labeler_id = Uuid::parse_str(&id).map_err(|_| StatusCode::BAD_REQUEST)?;
    let deleted = db::delete_labeler(&pool, &labeler_id).await
        .map_err(|_| StatusCode::INTERNAL_SERVER_ERROR)?;

    if deleted {
        Ok(StatusCode::NO_CONTENT)
    } else {
        Err(StatusCode::NOT_FOUND)
    }
}

fn default_true() -> bool { true }
