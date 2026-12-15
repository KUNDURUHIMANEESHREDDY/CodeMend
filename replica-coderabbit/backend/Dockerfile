# Dockerfile for Codrabitt Rust Backend
FROM rust:1.100-slim AS builder
WORKDIR /app

# Install build dependencies
RUN apt-get update && apt-get install -y \
    pkg-config \
    libssl-dev \
    libpq-dev \
    && rm -rf /var/lib/apt/lists/*

# Copy dependency files first for better layer caching
COPY Cargo.toml Cargo.lock ./
RUN mkdir src && echo "fn main() {}" > src/main.rs
RUN cargo build --release

# Copy source code and rebuild
COPY src ./src
RUN touch src/main.rs && cargo build --release

# Runtime image
FROM debian:bookworm-slim
WORKDIR /app

# Install runtime dependencies
RUN apt-get update && apt-get install -y \
    libssl3 \
    libpq5 \
    && rm -rf /var/lib/apt/lists/*

COPY --from=builder /app/target/release/codrabitt-backend /app/backend
COPY supabase_schema.sql /app/supabase_schema.sql

EXPOSE 3001

ENV DATABASE_URL=""
ENV JWT_SECRET=""
ENV SERVER_HOST=0.0.0.0
ENV SERVER_PORT=3001
ENV CORS_ALLOWED_ORIGINS="*"
ENV GITHUB_CLIENT_ID=""
ENV GITHUB_CLIENT_SECRET=""
ENV GITHUB_CALLBACK_URL=""
ENV GITLAB_CLIENT_ID=""
ENV GITLAB_CLIENT_SECRET=""
ENV GITLAB_CALLBACK_URL=""
ENV FRONTEND_URL=""

CMD ["./backend"]
