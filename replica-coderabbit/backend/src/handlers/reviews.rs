//! Review and Finding API handlers — matches Next.js /api/reviews and /api/findings contracts

use axum::{
    extract::{Path, Query},
    http::StatusCode,
    routing::{get, post, put},
    Json, Router,
};
use serde::Deserialize;
use uuid::Uuid;

use crate::{db, models::*};

pub fn reviews_routes() -> Router<()> {
    Router::new()
        .route("/reviews", get(list_reviews).post(create_review))
        .route("/reviews/:id", put(update_review_route))
        .route("/findings/:id", put(update_finding_route))
}

#[derive(Debug, Deserialize)]
pub struct ListReviewsQuery {
    pub pr_id: Option<String>,
}

async fn list_reviews(

    Query(query): Query<ListReviewsQuery>,
) -> Result<Json<ApiResponse<Vec<Review>>>, StatusCode> {
    let pool = crate::db::connect(&std::env::var("DATABASE_URL").unwrap())
        .await
        .map_err(|_| StatusCode::INTERNAL_SERVER_ERROR)?;

    let pr_id = Uuid::parse_str(&query.pr_id.ok_or(StatusCode::BAD_REQUEST)?)
        .map_err(|_| StatusCode::BAD_REQUEST)?;

    let reviews = db::list_reviews_by_pr(&pool, &pr_id).await
        .map_err(|_| StatusCode::INTERNAL_SERVER_ERROR)?;

    Ok(Json(ApiResponse::ok(reviews)))
}

#[derive(Debug, Deserialize)]
pub struct CreateReviewRequest {
    pub pr_id: String,
    pub reviewer_type: ReviewerType,
    pub source: ReviewSource,
    #[serde(default)]
    pub summary: Option<String>,
    #[serde(default)]
    pub verdict: Option<ReviewVerdict>,
}

async fn create_review(

    Json(payload): Json<CreateReviewRequest>,
) -> Result<Json<ApiResponse<Review>>, StatusCode> {
    let pool = crate::db::connect(&std::env::var("DATABASE_URL").unwrap())
        .await
        .map_err(|_| StatusCode::INTERNAL_SERVER_ERROR)?;

    let pr_id = Uuid::parse_str(&payload.pr_id).map_err(|_| StatusCode::BAD_REQUEST)?;

    let review = db::create_review(
        &pool,
        pr_id,
        payload.reviewer_type,
        payload.source,
        payload.summary.as_deref(),
        payload.verdict,
    ).await.map_err(|_| StatusCode::INTERNAL_SERVER_ERROR)?;

    Ok(Json(ApiResponse::ok(review)))
}

async fn update_review_route(

    Path(id): Path<String>,
    Json(payload): Json<serde_json::Value>,
) -> Result<Json<ApiResponse<Review>>, StatusCode> {
    let pool = crate::db::connect(&std::env::var("DATABASE_URL").unwrap())
        .await
        .map_err(|_| StatusCode::INTERNAL_SERVER_ERROR)?;

    let review_id = Uuid::parse_str(&id).map_err(|_| StatusCode::BAD_REQUEST)?;

    let summary = payload.get("summary").and_then(|v| v.as_str());
    let verdict = payload.get("verdict").and_then(|v| v.as_str()).and_then(|s| match s {
        "approved" => Some(ReviewVerdict::Approved),
        "changes_requested" => Some(ReviewVerdict::ChangesRequested),
        "commented" => Some(ReviewVerdict::Commented),
        "pending" => Some(ReviewVerdict::Pending),
        _ => None,
    });

    let review = db::update_review(&pool, &review_id, summary, verdict).await
        .map_err(|_| StatusCode::INTERNAL_SERVER_ERROR)?
        .ok_or(StatusCode::NOT_FOUND)?;

    Ok(Json(ApiResponse::ok(review)))
}

#[derive(Debug, Deserialize)]
pub struct UpdateFindingRequest {
    #[serde(default)]
    pub status: Option<FindingStatus>,
    #[serde(default)]
    pub ai_fix_applied: Option<bool>,
}

async fn update_finding_route(

    Path(id): Path<String>,
    Json(payload): Json<UpdateFindingRequest>,
) -> Result<Json<ApiResponse<Finding>>, StatusCode> {
    let pool = crate::db::connect(&std::env::var("DATABASE_URL").unwrap())
        .await
        .map_err(|_| StatusCode::INTERNAL_SERVER_ERROR)?;

    let finding_id = Uuid::parse_str(&id).map_err(|_| StatusCode::BAD_REQUEST)?;

    let finding = db::update_finding(&pool, &finding_id, payload.status, payload.ai_fix_applied).await
        .map_err(|_| StatusCode::INTERNAL_SERVER_ERROR)?
        .ok_or(StatusCode::NOT_FOUND)?;

    Ok(Json(ApiResponse::ok(finding)))
}
