from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def test_local_service_ports_are_bound_to_loopback_only() -> None:
    compose = (ROOT / "docker-compose.yml").read_text(encoding="utf-8")

    assert '"127.0.0.1:${POSTGRES_PORT:-5432}:5432"' in compose
    assert '"127.0.0.1:${REDIS_PORT:-6379}:6379"' in compose
    assert '"5432:5432"' not in compose
    assert '"6379:6379"' not in compose


def test_compose_refuses_missing_service_passwords() -> None:
    compose = (ROOT / "docker-compose.yml").read_text(encoding="utf-8")

    assert '${POSTGRES_PASSWORD:?Set POSTGRES_PASSWORD in .env}' in compose
    assert '${REDIS_PASSWORD:?Set REDIS_PASSWORD in .env}' in compose
    assert '"--requirepass"' in compose
    assert 'REDISCLI_AUTH=' in compose


def test_example_environment_uses_non_default_matching_redis_password() -> None:
    values = {}
    for line in (ROOT / ".env.example").read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            key, value = line.split("=", 1)
            values[key] = value

    assert values["POSTGRES_PASSWORD"].startswith("replace-with-")
    assert values["REDIS_PASSWORD"].startswith("replace-with-")
    assert values["REDIS_PASSWORD"] in values["AUTOFIX_REDIS_URL"]


def test_local_services_have_shell_expanded_readiness_healthchecks() -> None:
    compose = (ROOT / "docker-compose.yml").read_text(encoding="utf-8")

    assert compose.count("healthcheck:") == 2
    assert 'pg_isready -U "$$POSTGRES_USER" -d "$$POSTGRES_DB"' in compose
    assert 'REDISCLI_AUTH="$$REDIS_PASSWORD" redis-cli ping' in compose
    # Three-dollar forms mix a literal dollar with Compose-time interpolation,
    # so the container shell receives a variable name prefixed by the password.
    assert "$$\${POSTGRES_USER}" not in compose
    assert "$$\${POSTGRES_DB}" not in compose
    assert "$$\${REDIS_PASSWORD}" not in compose
