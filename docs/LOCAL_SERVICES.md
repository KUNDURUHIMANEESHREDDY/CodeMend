# Local database and cache services

The Compose file starts optional PostgreSQL and Redis services for local integration
work. Both services are restricted to the host loopback interface; they are not
exposed to other machines on the LAN.

## Configure credentials

Copy the example environment file:

```bash
cp .env.example .env
```

Generate **two independent 32-byte random values**, one for PostgreSQL and one
for Redis. Use hexadecimal output so the Redis password is safe to embed in a
URL without URI-escaping reserved characters.

On Linux/macOS, run this command twice and use a different result each time:

```bash
openssl rand -hex 32
```

On Windows PowerShell, run this block twice:

```powershell
$bytes = New-Object byte[] 32
$rng = [Security.Cryptography.RandomNumberGenerator]::Create()
$rng.GetBytes($bytes)
[BitConverter]::ToString($bytes).Replace('-', '').ToLowerInvariant()
$rng.Dispose()
```

Set the first value as `POSTGRES_PASSWORD` in `.env`. Set the second value
as `REDIS_PASSWORD` and use that exact same hexadecimal value in the password
portion of `AUTOFIX_REDIS_URL`, for example:

```dotenv
REDIS_PASSWORD=<second-64-character-hex-value>
AUTOFIX_REDIS_URL=redis://:<second-64-character-hex-value>@127.0.0.1:6379/0
```

Do not reuse the example placeholders, commit `.env`, or paste credential values
into issue comments. Keep the PostgreSQL and Redis values different.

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
