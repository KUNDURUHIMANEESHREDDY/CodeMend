//! MCP Servers API handlers — matches Next.js /api/mcp-servers contract

use axum::{
    extract::{Path, Query},
    http::StatusCode,
    routing::{delete, get, post, put},
    Json, Router,
};
use serde::Deserialize;
use serde_json::Value;
use uuid::Uuid;

use crate::{db, models::*};

pub fn mcp_servers_routes() -> Router<()> {
    Router::new()
        .route("/mcp-servers", get(list_mcp_servers).post(create_mcp_server))
        .route("/mcp-servers/:id", get(get_mcp_server).put(update_mcp_server).delete(delete_mcp_server))
        .route("/mcp-servers/:id/toggle", post(toggle_mcp_server))
}

#[derive(Debug, Deserialize)]
pub struct ListMCPServersQuery {
    pub org_id: Option<String>,
}

async fn list_mcp_servers(

    Query(query): Query<ListMCPServersQuery>,
) -> Result<Json<ApiResponse<Vec<MCPServer>>>, StatusCode> {
    let pool = crate::db::connect(&std::env::var("DATABASE_URL").unwrap())
        .await
        .map_err(|_| StatusCode::INTERNAL_SERVER_ERROR)?;

    let org_id = Uuid::parse_str(&query.org_id.ok_or(StatusCode::BAD_REQUEST)?)
        .map_err(|_| StatusCode::BAD_REQUEST)?;

    let items = db::list_mcp_servers(&pool, org_id).await
        .map_err(|_| StatusCode::INTERNAL_SERVER_ERROR)?;

    Ok(Json(ApiResponse::ok(items)))
}

#[derive(Debug, Deserialize)]
pub struct CreateMCPServerRequest {
    pub org_id: String,
    pub name: String,
    #[serde(default)]
    pub description: Option<String>,
    pub transport: MCPTransport,
    #[serde(default)]
    pub command: Option<String>,
    #[serde(default)]
    pub args: Option<Vec<String>>,
    #[serde(default)]
    pub url: Option<String>,
    #[serde(default)]
    pub env: Option<serde_json::Value>,
    #[serde(default = "default_true")]
    pub is_enabled: bool,
}

async fn create_mcp_server(

    Json(payload): Json<CreateMCPServerRequest>,
) -> Result<Json<ApiResponse<MCPServer>>, StatusCode> {
    let pool = crate::db::connect(&std::env::var("DATABASE_URL").unwrap())
        .await
        .map_err(|_| StatusCode::INTERNAL_SERVER_ERROR)?;

    let org_id = Uuid::parse_str(&payload.org_id).map_err(|_| StatusCode::BAD_REQUEST)?;

    let server = db::create_mcp_server(
        &pool,
        org_id,
        &payload.name,
        payload.description.as_deref(),
        payload.transport,
        payload.command.as_deref(),
        payload.args.as_deref(),
        payload.url.as_deref(),
        payload.env,
        payload.is_enabled,
    ).await.map_err(|_| StatusCode::INTERNAL_SERVER_ERROR)?;

    Ok(Json(ApiResponse::ok(server)))
}

async fn get_mcp_server(

    Path(id): Path<String>,
) -> Result<Json<ApiResponse<MCPServer>>, StatusCode> {
    let pool = crate::db::connect(&std::env::var("DATABASE_URL").unwrap())
        .await
        .map_err(|_| StatusCode::INTERNAL_SERVER_ERROR)?;

    let server_id = Uuid::parse_str(&id).map_err(|_| StatusCode::BAD_REQUEST)?;
    let server = db::get_mcp_server(&pool, &server_id).await
        .map_err(|_| StatusCode::INTERNAL_SERVER_ERROR)?
        .ok_or(StatusCode::NOT_FOUND)?;

    Ok(Json(ApiResponse::ok(server)))
}

#[derive(Debug, Deserialize)]
pub struct UpdateMCPServerRequest {
    #[serde(default)]
    pub name: Option<String>,
    #[serde(default)]
    pub description: Option<String>,
    #[serde(default)]
    pub transport: Option<MCPTransport>,
    #[serde(default)]
    pub command: Option<String>,
    #[serde(default)]
    pub args: Option<Vec<String>>,
    #[serde(default)]
    pub url: Option<String>,
    #[serde(default)]
    pub env: Option<serde_json::Value>,
    #[serde(default)]
    pub is_enabled: Option<bool>,
}

async fn update_mcp_server(

    Path(id): Path<String>,
    Json(payload): Json<UpdateMCPServerRequest>,
) -> Result<Json<ApiResponse<MCPServer>>, StatusCode> {
    let pool = crate::db::connect(&std::env::var("DATABASE_URL").unwrap())
        .await
        .map_err(|_| StatusCode::INTERNAL_SERVER_ERROR)?;

    let server_id = Uuid::parse_str(&id).map_err(|_| StatusCode::BAD_REQUEST)?;

    let server = db::update_mcp_server(
        &pool,
        &server_id,
        payload.name.as_deref(),
        payload.description.as_deref(),
        payload.transport,
        payload.command.as_deref(),
        payload.args.as_deref(),
        payload.url.as_deref(),
        payload.env,
        payload.is_enabled,
    ).await.map_err(|_| StatusCode::INTERNAL_SERVER_ERROR)?
    .ok_or(StatusCode::NOT_FOUND)?;

    Ok(Json(ApiResponse::ok(server)))
}

async fn delete_mcp_server(

    Path(id): Path<String>,
) -> Result<StatusCode, StatusCode> {
    let pool = crate::db::connect(&std::env::var("DATABASE_URL").unwrap())
        .await
        .map_err(|_| StatusCode::INTERNAL_SERVER_ERROR)?;

    let server_id = Uuid::parse_str(&id).map_err(|_| StatusCode::BAD_REQUEST)?;
    let deleted = db::delete_mcp_server(&pool, &server_id).await
        .map_err(|_| StatusCode::INTERNAL_SERVER_ERROR)?;

    if deleted {
        Ok(StatusCode::NO_CONTENT)
    } else {
        Err(StatusCode::NOT_FOUND)
    }
}

async fn toggle_mcp_server(

    Path(id): Path<String>,
) -> Result<Json<ApiResponse<MCPServer>>, StatusCode> {
    let pool = crate::db::connect(&std::env::var("DATABASE_URL").unwrap())
        .await
        .map_err(|_| StatusCode::INTERNAL_SERVER_ERROR)?;

    let server_id = Uuid::parse_str(&id).map_err(|_| StatusCode::BAD_REQUEST)?;
    let server = db::toggle_mcp_server(&pool, &server_id).await
        .map_err(|_| StatusCode::INTERNAL_SERVER_ERROR)?
        .ok_or(StatusCode::NOT_FOUND)?;

    Ok(Json(ApiResponse::ok(server)))
}

fn default_true() -> bool { true }
