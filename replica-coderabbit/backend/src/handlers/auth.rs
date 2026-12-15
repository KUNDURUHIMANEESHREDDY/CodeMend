//! Auth handlers — login, refresh, API key management, OAuth callbacks
//! Matches Next.js /api/auth contract

use axum::{
    extract::{Extension, Path},
    http::{HeaderMap, StatusCode},
    routing::{delete, get, post},
    Json, Router,
};
use serde::Deserialize;
use serde_json::json;

use crate::{
    auth::{extract_user_id_from_bearer, github_oauth_callback, github_oauth_url, gitlab_oauth_callback, gitlab_oauth_url, issue_token, verify_token, AuthState},
    db,
    models::*,
};
use sha2::{Digest, Sha256};
use std::sync::Arc;

pub fn auth_routes() -> Router<()> {
    Router::new()
        .route("/auth/login", post(login))
        .route("/auth/refresh", post(refresh_token))
        .route("/auth/api-keys", post(create_api_key).get(list_api_keys))
        .route("/auth/api-keys/:id", delete(delete_api_key))
        .route("/auth/oauth/github", post(github_oauth_start))
        .route("/auth/oauth/gitlab", post(gitlab_oauth_start))
        .route("/auth/oauth/github/callback", get(github_oauth_cb))
        .route("/auth/oauth/gitlab/callback", get(gitlab_oauth_cb))
}

// ============================================================================
// Login — email-based (dev mode: finds or creates user by email)
// ============================================================================

#[derive(Debug, Deserialize)]
pub struct LoginRequest {
    pub email: String,
    pub password: Option<String>, // optional — supports API key auth too
    pub api_key: Option<String>,
}

async fn login(
    Extension(state): Extension<Arc<AppState>>,
    Json(payload): Json<LoginRequest>,
) -> Result<Json<ApiResponse<LoginResponse>>, StatusCode> {
    let pool = &state.pool;
    let secret = &state.auth_config.jwt_secret;

    // Find or create user by email
    let user = match db::get_user_by_email(pool, &payload.email).await {
        Ok(Some(user)) => user,
        Ok(None) => {
            db::create_user(pool, &payload.email, None, Role::Member)
                .await
                .map_err(|_| StatusCode::INTERNAL_SERVER_ERROR)?
        }
        Err(_) => return Err(StatusCode::INTERNAL_SERVER_ERROR),
    };

    let token = issue_token(&user.id.to_string(), secret)
        .map_err(|_| StatusCode::INTERNAL_SERVER_ERROR)?;

    Ok(Json(ApiResponse::ok(LoginResponse {
        token,
        user: User {
            id: user.id,
            email: user.email,
            name: user.name,
            avatar_url: user.avatar_url,
            github_id: user.github_id,
            role: user.role,
            created_at: user.created_at,
            updated_at: user.updated_at,
        },
    })))
}

// ============================================================================
// Refresh token — re-issue a new JWT (simple stateless refresh)
// ============================================================================

#[derive(Debug, Deserialize)]
pub struct RefreshRequest {
    pub refresh_token: String,
}

async fn refresh_token(
    Extension(state): Extension<Arc<AppState>>,
    Json(payload): Json<RefreshRequest>,
) -> Result<Json<ApiResponse<LoginResponse>>, StatusCode> {
    let secret = &state.auth_config.jwt_secret;
    let pool = &state.pool;

    // Validate the refresh token (same verification as access token for now)
    let claims = verify_token(&payload.refresh_token, secret)
        .map_err(|_| StatusCode::UNAUTHORIZED)?;

    let user = db::get_user(pool, &uuid::Uuid::parse_str(&claims.sub).unwrap())
        .await
        .map_err(|_| StatusCode::INTERNAL_SERVER_ERROR)?
        .ok_or(StatusCode::UNAUTHORIZED)?;

    let token = issue_token(&user.id.to_string(), secret)
        .map_err(|_| StatusCode::INTERNAL_SERVER_ERROR)?;

    Ok(Json(ApiResponse::ok(LoginResponse {
        token,
        user: User {
            id: user.id,
            email: user.email,
            name: user.name,
            avatar_url: user.avatar_url,
            github_id: user.github_id,
            role: user.role,
            created_at: user.created_at,
            updated_at: user.updated_at,
        },
    })))
}

// ============================================================================
// API key management
// ============================================================================

#[derive(Debug, Deserialize)]
pub struct CreateApiKeyRequest {
    pub name: String,
    #[serde(default)]
    pub scopes: Vec<String>,
}

async fn create_api_key(
    Extension(state): Extension<Arc<AppState>>,
    // Extract user from Bearer token
    headers: HeaderMap,
    Json(payload): Json<CreateApiKeyRequest>,
) -> Result<Json<ApiResponse<serde_json::Value>>, StatusCode> {
    let secret = &state.auth_config.jwt_secret;
    let pool = &state.pool;

    let auth_header = headers
        .get("authorization")
        .and_then(|v| v.to_str().ok())
        .ok_or(StatusCode::UNAUTHORIZED)?;

    let user_id = extract_user_id_from_bearer(auth_header, secret)
        .ok_or(StatusCode::UNAUTHORIZED)?;
    let user_id = uuid::Uuid::parse_str(&user_id).map_err(|_| StatusCode::BAD_REQUEST)?;

    // Generate plaintext key + hash
    let plaintext = format!("sk_{}", uuid::Uuid::new_v4().to_string().replace('-', ""));
    let mut hasher = Sha256::new();
    hasher.update(plaintext.as_bytes());
    let key_hash = format!("{:x}", hasher.finalize());

    let _returned_plaintext = db::create_api_key(pool, &user_id, &key_hash, &payload.name)
        .await
        .map_err(|_| StatusCode::INTERNAL_SERVER_ERROR)?;

    Ok(Json(ApiResponse::ok(json!({
        "api_key": plaintext,
        "name": payload.name,
        "scopes": payload.scopes,
    }))))
}

async fn list_api_keys(
    Extension(state): Extension<Arc<AppState>>,
    headers: HeaderMap,
) -> Result<Json<ApiResponse<Vec<serde_json::Value>>>, StatusCode> {
    let secret = &state.auth_config.jwt_secret;
    let pool = &state.pool;

    let auth_header = headers
        .get("authorization")
        .and_then(|v| v.to_str().ok())
        .ok_or(StatusCode::UNAUTHORIZED)?;

    let user_id = extract_user_id_from_bearer(auth_header, secret)
        .ok_or(StatusCode::UNAUTHORIZED)?;
    let user_id = uuid::Uuid::parse_str(&user_id).map_err(|_| StatusCode::BAD_REQUEST)?;

    let keys = db::list_api_keys(pool, &user_id)
        .await
        .map_err(|_| StatusCode::INTERNAL_SERVER_ERROR)?;

    let keys_json: Vec<serde_json::Value> = keys
        .into_iter()
        .map(|(id, name, last_used_at)| {
            json!({
                "id": id,
                "name": name,
                "last_used_at": last_used_at.map(|d| d.to_rfc3339()),
            })
        })
        .collect();

    Ok(Json(ApiResponse::ok(keys_json)))
}

async fn delete_api_key(
    Extension(state): Extension<Arc<AppState>>,
    headers: HeaderMap,
    Path(id): Path<String>,
) -> Result<Json<ApiResponse<serde_json::Value>>, StatusCode> {
    let secret = &state.auth_config.jwt_secret;
    let pool = &state.pool;

    let auth_header = headers
        .get("authorization")
        .and_then(|v| v.to_str().ok())
        .ok_or(StatusCode::UNAUTHORIZED)?;

    let user_id = extract_user_id_from_bearer(auth_header, secret)
        .ok_or(StatusCode::UNAUTHORIZED)?;
    let user_id = uuid::Uuid::parse_str(&user_id).map_err(|_| StatusCode::BAD_REQUEST)?;

    let key_id = uuid::Uuid::parse_str(&id).map_err(|_| StatusCode::BAD_REQUEST)?;

    // Verify ownership before deleting
    if let Some((_, owner_id)) = db::get_api_key_by_hash(pool, &id).await.map_err(|_| StatusCode::INTERNAL_SERVER_ERROR)? {
        if owner_id != user_id {
            return Err(StatusCode::FORBIDDEN);
        }
    }

    let deleted = db::delete_api_key(pool, &key_id)
        .await
        .map_err(|_| StatusCode::INTERNAL_SERVER_ERROR)?;

    if !deleted {
        return Err(StatusCode::NOT_FOUND);
    }

    Ok(Json(ApiResponse::ok(json!({ "deleted": true }))))
}

// ============================================================================
// OAuth start endpoints (return authorization URL)
// ============================================================================

#[derive(Debug, Deserialize)]
pub struct OAuthStartRequest {
    pub state: String,
}

async fn github_oauth_start(
    Extension(_state): Extension<Arc<AppState>>,
    Json(payload): Json<OAuthStartRequest>,
) -> Result<Json<ApiResponse<serde_json::Value>>, StatusCode> {
    let auth = AuthState::new().map_err(|_| StatusCode::INTERNAL_SERVER_ERROR)?;
    let url = github_oauth_url(&payload.state, &auth);
    Ok(Json(ApiResponse::ok(json!({ "url": url }))))
}

async fn gitlab_oauth_start(
    Extension(_state): Extension<Arc<AppState>>,
    Json(payload): Json<OAuthStartRequest>,
) -> Result<Json<ApiResponse<serde_json::Value>>, StatusCode> {
    let auth = AuthState::new().map_err(|_| StatusCode::INTERNAL_SERVER_ERROR)?;
    let url = gitlab_oauth_url(&payload.state, &auth);
    Ok(Json(ApiResponse::ok(json!({ "url": url }))))
}

// ============================================================================
// OAuth callback endpoints
// ============================================================================

#[derive(Debug, Deserialize)]
pub struct OAuthCallbackQuery {
    pub code: String,
    pub state: String,
}

async fn github_oauth_cb(
    Extension(state): Extension<Arc<AppState>>,
    axum::extract::Query(query): axum::extract::Query<OAuthCallbackQuery>,
) -> Result<Json<ApiResponse<serde_json::Value>>, StatusCode> {
    let auth = AuthState::new().map_err(|_| StatusCode::INTERNAL_SERVER_ERROR)?;
    let result = github_oauth_callback(&query.code, &auth)
        .await
        .map_err(|_| StatusCode::BAD_REQUEST)?;

    // Parse "github:{id}:{email}:{name}"
    let parts: Vec<&str> = result.splitn(4, ':').collect();
    if parts.len() < 3 {
        return Err(StatusCode::BAD_REQUEST);
    }

    let _github_id = parts[1];
    let email = parts[2];
    let name = if parts.len() > 3 { parts[3] } else { "" };

    let pool = &state.pool;
    let secret = &state.auth_config.jwt_secret;

    let user = match db::get_user_by_email(pool, email).await {
        Ok(Some(user)) => user,
        Ok(None) => {
            db::create_user(pool, email, if name.is_empty() { None } else { Some(name) }, Role::Member)
                .await
                .map_err(|_| StatusCode::INTERNAL_SERVER_ERROR)?
        }
        Err(_) => return Err(StatusCode::INTERNAL_SERVER_ERROR),
    };

    let token = issue_token(&user.id.to_string(), secret)
        .map_err(|_| StatusCode::INTERNAL_SERVER_ERROR)?;

    Ok(Json(ApiResponse::ok(json!({
        "token": token,
        "user": {
            "id": user.id,
            "email": user.email,
            "role": user.role,
        }
    }))))
}

async fn gitlab_oauth_cb(
    Extension(state): Extension<Arc<AppState>>,
    axum::extract::Query(query): axum::extract::Query<OAuthCallbackQuery>,
) -> Result<Json<ApiResponse<serde_json::Value>>, StatusCode> {
    let auth = AuthState::new().map_err(|_| StatusCode::INTERNAL_SERVER_ERROR)?;
    let result = gitlab_oauth_callback(&query.code, &auth)
        .await
        .map_err(|_| StatusCode::BAD_REQUEST)?;

    let parts: Vec<&str> = result.splitn(4, ':').collect();
    if parts.len() < 3 {
        return Err(StatusCode::BAD_REQUEST);
    }

    let email = parts[2];
    let name = if parts.len() > 3 { parts[3] } else { "" };

    let pool = &state.pool;
    let secret = &state.auth_config.jwt_secret;

    let user = match db::get_user_by_email(pool, email).await {
        Ok(Some(user)) => user,
        Ok(None) => {
            db::create_user(pool, email, if name.is_empty() { None } else { Some(name) }, Role::Member)
                .await
                .map_err(|_| StatusCode::INTERNAL_SERVER_ERROR)?
        }
        Err(_) => return Err(StatusCode::INTERNAL_SERVER_ERROR),
    };

    let token = issue_token(&user.id.to_string(), secret)
        .map_err(|_| StatusCode::INTERNAL_SERVER_ERROR)?;

    Ok(Json(ApiResponse::ok(json!({
        "token": token,
        "user": {
            "id": user.id,
            "email": user.email,
            "role": user.role,
        }
    }))))
}
