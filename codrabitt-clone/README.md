# CodeRabbit API Clone

Production-ready replica of the CodeRabbit API, built with FastAPI and PostgreSQL.

## Overview

This project provides a full CodeRabbit API clone with the following features:

- **Findings management** (CRUD operations)
- **Verification runs** lifecycle
- **Triage items** management
- **Repository configuration**
- **Dual authentication** (Supabase JWT + API key)
- **Rate limiting**
- **Webhook support**
- **PostgreSQL persistence**
- **Docker** and **Kubernetes** deployment

## Quick Start

```bash
# 1. Clone and set up environment
cp .env.example .env
# Edit .env with your PostgreSQL connection details

# 2. Start the services
docker-compose up -d

# 3. Initialize the database
docker-compose exec api alembic upgrade head

# 4. The API is available at http://localhost:8000
```

## API Base URL

```
http://localhost:8000/api/v1
```

## Authentication

### Supabase JWT

```
Authorization: Bearer <jwt_token>
```

### API Key

```
X-API-Key: <api_key>
```

Both auth methods support scope checking. The clone uses dual-auth: try JWT first, fall back to API key.

## Docker

```bash
# Build
docker build -t codrabitt-clone .

# Run
docker run -d -p 8000:8000 --env-file .env codrabitt-clone
```

## Kubernetes

```bash
kubectl apply -f k8s/
```

## Endpoints

### Findings

```
GET    /api/v1/findings          # List findings
POST   /api/v1/findings          # Create finding
GET    /api/v1/findings/{id}     # Get finding
PATCH  /api/v1/findings/{id}     # Update finding
DELETE /api/v1/findings/{id}     # Delete finding
```

### Verification Runs

```
GET    /api/v1/verify/runs          # List runs
POST   /api/v1/verify/runs          # Start run
GET    /api/v1/verify/runs/{id}     # Get run status
POST /api/v1/verify/runs/{id}/finish  # Finish run
```

### Triage

```
GET    /api/v1/triage               # List triage items
PATCH  /api/v1/triage               # Update triage item
```

### Repository Config

```
GET    /api/v1/repo-config          # Get config
PATCH  /api/v1/repo-config          # Update config
```

## Environment Variables

See `.env.example` for all supported variables.

## Development

```bash
# Run without Docker
pip install -r requirements.txt
uvicorn app.main:app --reload
```