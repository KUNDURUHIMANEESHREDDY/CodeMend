use axum::{
    extract::Extension,
    routing::get,
    Router,
};
use codrabitt_backend::{
    auth::AuthConfig,
    db::DbPool,
    handlers::{
        auth::auth_routes,
        integrations::integrations_routes,
        labelers::labelers_routes,
        mcp_servers::mcp_servers_routes,
        post_merge_actions::post_merge_actions_routes,
        prs::prs_routes,
        repos::repos_routes,
        reviews::reviews_routes,
        triage::triage_routes,
        webhooks::webhooks_routes,
    },
    middleware::cors_layer,
    models::AppState,
};
use std::{
    net::SocketAddr,
    sync::Arc,
};
use tracing_subscriber::{layer::SubscriberExt, util::SubscriberInitExt};

#[tokio::main]
async fn main() {
    tracing_subscriber::registry()
        .with(tracing_subscriber::EnvFilter::new(
            std::env::var("RUST_LOG").unwrap_or_else(|_| "codrabitt_backend=info,tower_http=debug".into()),
        ))
        .with(tracing_subscriber::fmt::layer())
        .init();

    dotenvy::dotenv().ok();

    let database_url = std::env::var("DATABASE_URL").expect("DATABASE_URL must be set");
    let pool = DbPool::connect(&database_url)
        .await
        .expect("Failed to connect to database");

    let auth_config = AuthConfig::from_env();

    let app_state = Arc::new(AppState {
        auth_config,
        pool,
    });

    // Build the API router (Router<()> — state is provided via Extension)
    let api_routes = Router::new()
        .merge(auth_routes())
        .merge(repos_routes())
        .merge(prs_routes())
        .merge(reviews_routes())
        .merge(triage_routes())
        .merge(webhooks_routes())
        .merge(integrations_routes())
        .merge(labelers_routes())
        .merge(mcp_servers_routes())
        .merge(post_merge_actions_routes());

    let app = Router::new()
        .route("/health", get(health_check))
        .nest("/api", api_routes)
        .layer(Extension(app_state))
        .layer(cors_layer())
        .layer(tower_http::trace::TraceLayer::new_for_http());

    let addr = SocketAddr::from(([0, 0, 0, 0], 3001));
    tracing::info!("Listening on http://{}", addr);

    let listener = tokio::net::TcpListener::bind(addr).await.unwrap();
    axum::serve(listener, app).await.unwrap();
}

async fn health_check() -> &'static str {
    "ok"
}
