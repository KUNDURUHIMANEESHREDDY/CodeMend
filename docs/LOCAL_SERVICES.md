# Local database and cache services

The Compose file starts optional PostgreSQL and Redis services for local integration
work. Both services are restricted to the host loopback interface; they are not
exposed to other machines on the LAN.

## Configure credentials

Copy the example environment file and replace both placeholder passwords with
independent, high-entropy values:

```bash
cp .env.example .env
```

Keep `REDIS_PASSWORD` and the password embedded in `AUTOFIX_REDIS_URL` identical.
Do not commit `.env`, paste its values into issue comments, or use the example
placeholders outside a disposable local environment.

## Start and inspect services

```bash
docker compose config --quiet
docker compose up -d
docker compose ps
```

PostgreSQL and Redis expose host ports only on `127.0.0.1`. Compose health checks
wait for PostgreSQL readiness and authenticated Redis PING before reporting the
services healthy.

The application keeps SQLite as its default database in `.env.example`. Point
`AUTOFIX_DATABASE_URL` at PostgreSQL only after installing the matching SQLAlchemy
driver and running the documented Alembic migrations. Starting the PostgreSQL
container alone does not migrate or switch application data.

## Stop services

```bash
docker compose down
```

The named `pgdata` volume is retained. Removing volumes is intentionally not part
of the normal stop command because it would delete local database state.
