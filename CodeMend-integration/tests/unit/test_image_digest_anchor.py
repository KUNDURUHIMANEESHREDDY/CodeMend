"""The manifest anchors the image, not only the tool versions.

A tag can be moved; a digest cannot. The base sandbox image is therefore
recorded by its sha256 digest in the operator's manifest, the derived image is
built FROM that digest, and a base whose digest differs from the recorded one
is refused - naming both digests - instead of silently installing whatever
the tag points at today.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from autofix_os.domain.errors import ConfigurationError, SandboxError
from autofix_os.sandbox.prove import (
    IMAGE_DIGEST_KEY,
    derived_dockerfile,
    derived_label,
    manifest_image,
    manifest_image_digest,
    manifest_path,
    pinned_base_reference,
    plan_derived_image,
)


def test_the_manifest_records_the_base_images_digest() -> None:
    """The digest lives next to the version pins, in the operator's own file."""
    settings = manifest_image(manifest_path())

    assert IMAGE_DIGEST_KEY in settings
    digest = manifest_image_digest(manifest_path())
    assert digest.startswith("sha256:")
    assert len(digest) == len("sha256:") + 64
    assert all(char in "0123456789abcdef" for char in digest.split(":")[1])


def test_a_manifest_without_a_digest_is_a_configuration_error(tmp_path: Path) -> None:
    broken = tmp_path / "scanner-versions.toml"
    broken.write_text(
        '[image]\nbase = "python:3.11-slim"\npython = "3.11"\n', encoding="utf-8"
    )

    with pytest.raises(ConfigurationError):
        manifest_image_digest(broken)


def test_a_malformed_digest_is_a_configuration_error(tmp_path: Path) -> None:
    broken = tmp_path / "scanner-versions.toml"
    broken.write_text(
        '[image]\nbase = "python:3.11-slim"\npython = "3.11"\n'
        'sandbox_image_digest = "not-a-digest"\n',
        encoding="utf-8",
    )

    with pytest.raises(ConfigurationError):
        manifest_image_digest(broken)


def test_the_generated_dockerfile_pins_the_base_by_digest() -> None:
    """A moved tag must not change what the build installs."""
    digest = "sha256:" + "ab" * 32

    dockerfile = derived_dockerfile("autofix-sandbox:scanner-tools", "repo=x", digest=digest)

    assert f"FROM autofix-sandbox:scanner-tools@{digest}" in dockerfile
    assert pinned_base_reference("autofix-sandbox:scanner-tools", digest) == (
        f"autofix-sandbox:scanner-tools@{digest}"
    )


def test_the_label_records_the_base_digest() -> None:
    """A derived image says what it was built from immutably."""
    digest = "sha256:" + "cd" * 32

    label = derived_label(
        Path("C:/repo"), "autofix-sandbox:scanner-tools", "deadbeef", base_digest=digest
    )

    assert f"base_digest={digest}" in label
    # The existing contract stays: repo, base and lock.
    assert "repo=" in label
    assert "base=autofix-sandbox:scanner-tools" in label
    assert "lock=deadbeef" in label


def test_the_plan_carries_the_digest_from_the_manifest(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    house = tmp_path / "wheelhouse"
    house.mkdir()
    (house / "requirements.lock").write_text("", encoding="utf-8")

    plan = plan_derived_image(repo, house, base_image="autofix-sandbox:scanner-tools")

    assert plan.base_digest == manifest_image_digest()
    assert f"@{plan.base_digest}" in plan.dockerfile


def test_a_base_whose_digest_does_not_match_is_refused(
    tmp_path: Path, monkeypatch
) -> None:
    """The build refuses a base it cannot prove, naming both digests."""
    import autofix_os.sandbox.prove as prove_module

    repo = tmp_path / "repo"
    repo.mkdir()
    house = tmp_path / "wheelhouse"
    house.mkdir()
    (house / "requirements.lock").write_text("", encoding="utf-8")
    expected = "sha256:" + "11" * 32
    seen = "sha256:" + "22" * 32

    class _FakeBroker:
        image = "autofix-sandbox:derived-test"

        def runtime_ready(self) -> tuple[bool, str]:
            return True, "Docker runtime ready."

        def image_digest(self, image: str | None = None) -> str:
            return seen

        def build_image(self, *args, **kwargs) -> tuple[int, str]:
            raise AssertionError("the build must not run when the base digest differs")

    monkeypatch.setattr(prove_module, "ContainerSandboxBroker", lambda *a, **k: _FakeBroker())

    with pytest.raises(SandboxError) as excinfo:
        prove_module.build_derived_image(
            repo,
            house,
            base_image="autofix-sandbox:scanner-tools",
            expected_digest=expected,
        )

    message = str(excinfo.value)
    assert seen in message
    assert expected in message
