//! Authentication: JWT issuance/verification, OAuth (GitHub/GitLab), API keys.

use crate::models::{AuthUser, Claims, LoginRequest, LoginResponse, Role, User};
use chrono::{Utc, Duration};
use jsonwebtoken::{decode, encode, Algorithm, DecodingKey, EncodingKey, Header, Validation};
use std::sync::Arc;
use tokio::sync::RwLock;

// ============================================================================
// Auth state
// ============================================================================

#[derive(Clone)]
pub struct AuthState {
    pub jwt_secret: String,
    pub github_client_id: String,
    pub github_client_secret: String,
    pub gitlab_client_id: String,
    pub gitlab_client_secret: String,
    pub base_url: String,
}

impl AuthState {
    pub fn new() -> Result<Self, Box<dyn std::error::Error + Send + Sync>> {
        Ok(Self {
            jwt_secret: std::env::var("JWT_SECRET").unwrap_or_else(|_| "dev-secret-change-me".to_string()),
            github_client_id: std::env::var("GITHUB_CLIENT_ID").unwrap_or_default(),
            github_client_secret: std::env::var("GITHUB_CLIENT_SECRET").unwrap_or_default(),
            gitlab_client_id: std::env::var("GITLAB_CLIENT_ID").unwrap_or_default(),
            gitlab_client_secret: std::env::var("GITLAB_CLIENT_SECRET").unwrap_or_default(),
            base_url: std::env::var("BASE_URL").unwrap_or_else(|_| "http://localhost:3001".to_string()),
        })
    }
}

// ============================================================================
// JWT helpers
// ============================================================================

pub fn issue_token(user_id: &str, secret: &str) -> Result<String, jsonwebtoken::errors::Error> {
    let now = Utc::now();
    let exp = (now + Duration::hours(24)).timestamp() as usize;
    let iat = now.timestamp() as usize;

    let claims = Claims {
        sub: user_id.to_string(),
        exp,
        iat,
    };

    encode(
        &Header::new(Algorithm::HS256),
        &claims,
        &EncodingKey::from_secret(secret.as_bytes()),
    )
}

pub fn verify_token(token: &str, secret: &str) -> Result<Claims, jsonwebtoken::errors::Error> {
    decode::<Claims>(
        token,
        &DecodingKey::from_secret(secret.as_bytes()),
        &Validation::new(Algorithm::HS256),
    )
    .map(|data| data.claims)
}

// ============================================================================
// Auth extractor state (for Axum)
// ============================================================================

#[derive(Debug, Clone)]
pub struct AuthConfig {
    pub jwt_secret: String,
}

impl AuthConfig {
    pub fn from_env() -> Self {
        Self {
            jwt_secret: std::env::var("JWT_SECRET").unwrap_or_else(|_| "dev-secret-change-me".to_string()),
        }
    }
}

// Extract user ID from Bearer token
pub fn extract_user_id_from_bearer(token: &str, secret: &str) -> Option<String> {
    let token = token.strip_prefix("Bearer ").unwrap_or(token);
    verify_token(token, secret).ok().map(|c| c.sub)
}

// ============================================================================
// GitHub OAuth
// ============================================================================

pub fn github_oauth_url(state: &str, auth: &AuthState) -> String {
    format!(
        "https://github.com/login/oauth/authorize?client_id={}&redirect_uri={}/api/auth/github/callback&scope=repo,read:user&state={}",
        auth.github_client_id,
        auth.base_url,
        state
    )
}

pub async fn github_oauth_callback(
    code: &str,
    auth: &AuthState,
) -> Result<String, Box<dyn std::error::Error + Send + Sync>> {
    let client = reqwest::Client::new();
    let token_response: serde_json::Value = client
        .post("https://github.com/login/oauth/access_token")
        .header("Accept", "application/json")
        .json(&serde_json::json!({
            "client_id": auth.github_client_id,
            "client_secret": auth.github_client_secret,
            "code": code,
            "redirect_uri": format!("{}/api/auth/github/callback", auth.base_url),
        }))
        .send()
        .await?
        .json()
        .await?;

    let access_token = token_response["access_token"]
        .as_str()
        .ok_or("No access token from GitHub")?;

    // Get user info
    let user_response: serde_json::Value = client
        .get("https://api.github.com/user")
        .header("Authorization", format!("Bearer {}", access_token))
        .header("User-Agent", "codrabitt-backend")
        .send()
        .await?
        .json()
        .await?;

    let github_id = user_response["id"].as_u64().map(|v| v.to_string()).unwrap_or_default();
    let email = user_response["email"].as_str().unwrap_or("").to_string();
    let name = user_response["name"].as_str().map(|s| s.to_string()).unwrap_or_default();

    Ok(format!("github:{}:{}:{}", github_id, email, name))
}

// ============================================================================
// GitLab OAuth
// ============================================================================

pub fn gitlab_oauth_url(state: &str, auth: &AuthState) -> String {
    format!(
        "https://gitlab.com/oauth/authorize?client_id={}&redirect_uri={}/api/auth/gitlab/callback&scope=read_user,api&state={}",
        auth.gitlab_client_id,
        auth.base_url,
        state
    )
}

pub async fn gitlab_oauth_callback(
    code: &str,
    auth: &AuthState,
) -> Result<String, Box<dyn std::error::Error + Send + Sync>> {
    let client = reqwest::Client::new();
    let token_response: serde_json::Value = client
        .post("https://gitlab.com/oauth/token")
        .json(&serde_json::json!({
            "client_id": auth.gitlab_client_id,
            "client_secret": auth.gitlab_client_secret,
            "code": code,
            "grant_type": "authorization_code",
            "redirect_uri": format!("{}/api/auth/gitlab/callback", auth.base_url),
        }))
        .send()
        .await?
        .json()
        .await?;

    let access_token = token_response["access_token"]
        .as_str()
        .ok_or("No access token from GitLab")?;

    let user_response: serde_json::Value = client
        .get("https://gitlab.com/api/v4/user")
        .header("Authorization", format!("Bearer {}", access_token))
        .send()
        .await?
        .json()
        .await?;

    let gitlab_id = user_response["id"].as_u64().map(|v| v.to_string()).unwrap_or_default();
    let email = user_response["email"].as_str().unwrap_or("").to_string();
    let name = user_response["name"].as_str().map(|s| s.to_string()).unwrap_or_default();

    Ok(format!("gitlab:{}:{}:{}", gitlab_id, email, name))
}
