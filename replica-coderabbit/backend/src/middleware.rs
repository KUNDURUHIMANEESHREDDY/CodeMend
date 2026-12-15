//! Middleware: CORS, tracing, auth extraction.

use axum::{
    extract::{Extension, State},
    http::{Request, StatusCode},
    middleware::Next,
    response::Response,
    body::Body,
};
use std::sync::Arc;
use tower_http::cors::{Any, CorsLayer};

use crate::auth::AuthConfig;

pub fn cors_layer() -> CorsLayer {
    CorsLayer::new()
        .allow_origin(Any)
        .allow_methods(Any)
        .allow_headers(Any)
        .allow_credentials(false)
}

pub fn trace_layer() {
    let _ = tower_http::trace::TraceLayer::new_for_http();
}

// Auth middleware: extracts Bearer token and validates JWT
pub async fn auth_middleware(
    Extension(auth_config): Extension<Arc<AuthConfig>>,
    request: Request<Body>,
    next: Next,
) -> Result<Response, StatusCode> {
    let headers = request.headers();
    let auth_header = headers
        .get("authorization")
        .and_then(|v| v.to_str().ok())
        .ok_or(StatusCode::UNAUTHORIZED)?;

    let token = auth_header.strip_prefix("Bearer ").ok_or(StatusCode::UNAUTHORIZED)?;

    // Verify token — just validate, don't block on user lookup yet
    crate::auth::verify_token(token, &auth_config.jwt_secret)
        .map_err(|_| StatusCode::UNAUTHORIZED)?;

    Ok(next.run(request).await)
}
