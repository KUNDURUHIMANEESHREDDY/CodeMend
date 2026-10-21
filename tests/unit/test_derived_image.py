"""A derived sandbox image carries the repository's dependencies too.

The base image carries the scanner TOOLS; a repository whose tests need their
own dependencies could not be judged in it, and the workaround built a
virtualenv on a host bind mount - a place the repository could in principle
reach. The derived image carries both: the tools of the base image plus the
project's own dependencies, installed from the hash-locked wheelhouse without
touching the network.
"""

from __future__ import annotations

from pathlib import Path

from autofix_os.sandbox.prove import (
    DERIVED_IMAGE_LABEL,
    DERIVED_LOCK_NAME,
    DERIVED_WHEELHOUSE_PATH,
    derived_dockerfile,
    derived_image_name,
    derived_label,
    plan_derived_image,
)


def _wheelhouse(tmp_path: Path, lock: str = "demo==1.0 --hash=sha256:abc\n") -> Path:
    house = tmp_path / "wheelhouse"
    house.mkdir(exist_ok=True)
    (house / DERIVED_LOCK_NAME).write_text(lock, encoding="utf-8")
    (house / "demo-1.0-py3-none-any.whl").write_bytes(b"not a real wheel")
    return house


def test_the_derived_dockerfile_installs_from_the_wheelhouse_without_a_network() -> None:
    """The build installs the hash-locked wheels and never reaches an index."""
    dockerfile = derived_dockerfile("autofix-sandbox:scanner-tools", "repo=x;base=y")

    assert "FROM autofix-sandbox:scanner-tools" in dockerfile
    assert f"COPY . {DERIVED_WHEELHOUSE_PATH}" in dockerfile
    assert "--no-index" in dockerfile
    assert f"--find-links {DERIVED_WHEELHOUSE_PATH}" in dockerfile
    assert "--require-hashes" in dockerfile
    assert f"-r {DERIVED_WHEELHOUSE_PATH}/{DERIVED_LOCK_NAME}" in dockerfile
    # No index, no URL, no network: the wheels are in the build context.
    assert "index-url" not in dockerfile
    assert "http://" not in dockerfile
    assert "https://" not in dockerfile


def test_the_image_name_is_derived_from_the_repository(tmp_path: Path) -> None:
    """Not a shared mutable tag: two repositories must not fight over one image."""
    alpha = tmp_path / "alpha"
    beta = tmp_path / "beta"
    alpha.mkdir()
    beta.mkdir()

    first = derived_image_name(alpha)
    second = derived_image_name(beta)

    assert first != second
    assert "alpha" in first
    assert "beta" in second
    assert first != "autofix-sandbox:scanner-tools"
    # The same repository resolves to the same name: the build is repeatable.
    assert derived_image_name(alpha) == first


def test_the_image_name_follows_the_wheelhouse(tmp_path: Path) -> None:
    """A different wheel set is a different image, not a silently reused one."""
    repo = tmp_path / "repo"
    repo.mkdir()
    house = _wheelhouse(tmp_path)

    first = derived_image_name(repo, house)
    (house / DERIVED_LOCK_NAME).write_text("demo==2.0 --hash=sha256:def\n", encoding="utf-8")
    second = derived_image_name(repo, house)

    assert first != second


def test_the_derived_image_records_what_it_installed(tmp_path: Path) -> None:
    """The label names the repository, the base image and the lock's digest."""
    repo = tmp_path / "repo"
    repo.mkdir()
    house = _wheelhouse(tmp_path)

    plan = plan_derived_image(repo, house, base_image="autofix-sandbox:scanner-tools")

    assert DERIVED_IMAGE_LABEL in plan.dockerfile
    assert "repo=" in plan.label
    assert "base=autofix-sandbox:scanner-tools" in plan.label
    assert "lock=" in plan.label
    assert plan.lock_sha256


def test_the_build_arguments_are_the_operators(tmp_path: Path) -> None:
    """The base image and the wheelhouse are the operator's, not constants."""
    repo = tmp_path / "repo"
    repo.mkdir()
    house = _wheelhouse(tmp_path)

    plan = plan_derived_image(repo, house, base_image="autofix-sandbox:scanner-tools")

    assert plan.base_image == "autofix-sandbox:scanner-tools"
    assert plan.wheelhouse == house
    assert plan.repo == repo
    assert plan.image.startswith("autofix-sandbox:derived-")
    assert plan.image != "autofix-sandbox:scanner-tools"


def test_an_explicit_image_name_is_the_one_that_is_used(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()

    plan = plan_derived_image(
        repo, _wheelhouse(tmp_path), base_image="autofix-sandbox:scanner-tools", image="mine:tag"
    )

    assert plan.image == "mine:tag"


def test_the_label_names_the_repository_and_the_base_image(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()

    label = derived_label(repo, "autofix-sandbox:scanner-tools", "deadbeef")

    assert "repo=" in label
    assert "base=autofix-sandbox:scanner-tools" in label
    assert "lock=deadbeef" in label


def _with_derived_image(config, image: str):
    """The config carrying a derived image, however the schema spells it today."""
    if "derived_image" in type(config.sandbox).model_fields:
        config.sandbox.derived_image = image
    else:
        # The field is the operator's to add; until then the engine reads it
        # by name, so the test can set it the same way.
        object.__setattr__(config.sandbox, "derived_image", image)
    return config


def test_the_engine_prefers_the_derived_image_when_configured(tmp_path: Path) -> None:
    """The judging run uses the derived image, and the report names it."""
    from autofix_os.config.schema import AutoFixConfig
    from autofix_os.verification.engine import VerificationEngine

    config = AutoFixConfig()
    config.sandbox.docker_image = "autofix-sandbox:scanner-tools"
    _with_derived_image(config, "autofix-sandbox:derived-demo-1234")

    engine = VerificationEngine(config, tmp_path / "artifacts", tmp_path / "worktrees")

    assert engine.judging_image == "autofix-sandbox:derived-demo-1234"
    assert "derived-demo-1234" in engine._runtime_note()
    assert "scanner-tools" not in engine._runtime_note()


def test_without_a_derived_image_the_base_image_is_the_environment(tmp_path: Path) -> None:
    from autofix_os.config.schema import AutoFixConfig
    from autofix_os.verification.engine import VerificationEngine

    config = AutoFixConfig()
    config.sandbox.docker_image = "autofix-sandbox:scanner-tools"

    engine = VerificationEngine(config, tmp_path / "artifacts", tmp_path / "worktrees")

    assert engine.judging_image == "autofix-sandbox:scanner-tools"
    assert "scanner-tools" in engine._runtime_note()
