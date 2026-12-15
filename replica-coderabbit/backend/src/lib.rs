//! CodeRabbit Clone Backend — Rust API server
//!
//! Axum-based REST API with Supabase (PostgreSQL) database,
//! JWT authentication, GitHub/GitLab OAuth, and webhook handlers.

pub mod auth;
pub mod db;
pub mod handlers;
pub mod middleware;
pub mod models;
