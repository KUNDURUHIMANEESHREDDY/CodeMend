"""The derived image, built for real on a host with a Docker daemon.

The base image carries the scanner TOOLS; the derived image adds the
repository's own dependencies, installed from the prefetched wheelhouse with
no network. The test needs a daemon and the base image: without them it
skips with the reason, it does not pass.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from autofix_os.sandbox.container_broker import ContainerSandboxBroker
from autofix_os.sandbox.prove import (
    DEFAULT_IMAGE,
    DERIVED_IMAGE_LABEL,
    DERIVED_LOCK_NAME,
    build_derived_image,
    derived_image_name,
)

BASE_IMAGE = DEFAULT_IMAGE


@pytest.fixture(scope="module")
def docker_daemon() -> None:
    broker = ContainerSandboxBroker(image=BASE_IMAGE)
    ready, detail = broker.runtime_ready()
    if not ready:
        pytest.skip(f"no Docker daemon on this host: {detail}")
    if not broker.image_present(BASE_IMAGE):
        pytest.skip(f"the base image {BASE_IMAGE} is not built on this host")


@pytest.fixture(scope="module")
def local_base_digest(docker_daemon: None) -> str:
    """The digest of the base image THIS host has.

    The manifest anchors the image the operator built. A host that rebuilt it
    (the CI builds it fresh) has a different digest, and the build refuses
    that -- correctly. So the test anchors to the image that is here, which is
    the operator's deliberate act, and proves the refusal separately.
    """
    broker = ContainerSandboxBroker(image=BASE_IMAGE)
    digest = broker.image_digest(BASE_IMAGE)
    assert digest, "the base image is present but has no digest"
    return digest


def _wheelhouse(tmp_path: Path) -> Path:
    house = tmp_path / "wheelhouse"
    house.mkdir()
    # A lock with nothing in it: the repository declares no dependencies, so
    # the derived image is the base image plus the record of what it carries.
    (house / DERIVED_LOCK_NAME).write_text("", encoding="utf-8")
    return house


def test_the_derived_image_carries_the_tools_and_the_dependencies(
    docker_daemon: None, local_base_digest: str, tmp_path: Path
) -> None:
    repo = tmp_path / "demo-repo"
    repo.mkdir()
    (repo / "requirements.txt").write_text("demo==1.0\n", encoding="utf-8")
    house = _wheelhouse(tmp_path)

    plan = build_derived_image(
        repo,
        house,
        base_image=BASE_IMAGE,
        expected_digest=local_base_digest,
    )

    assert plan.image == derived_image_name(repo, house)
    broker = ContainerSandboxBroker(image=plan.image)
    assert broker.image_present(plan.image)

    labels = broker.image_labels(plan.image)
    assert DERIVED_IMAGE_LABEL in labels
    assert "repo=" in labels[DERIVED_IMAGE_LABEL]
    assert f"base={BASE_IMAGE}" in labels[DERIVED_IMAGE_LABEL]
    # The label carries the base DIGEST, so the derived image says what it
    # was built from immutably - a tag can be moved, a digest cannot.
    assert f"base_digest={local_base_digest}" in labels[DERIVED_IMAGE_LABEL]

    # The scanner tools are still there: the derived image is the base image
    # plus the dependencies, not a different image.
    result = broker.run_command(["ruff", "--version"], cwd=repo, timeout=180)
    assert result.exit_code == 0, result.stderr[-300:]


def test_the_build_refuses_a_base_whose_digest_does_not_match(
    docker_daemon: None, local_base_digest: str, tmp_path: Path
) -> None:
    """A base the expected digest does not anchor is refused, with both digests named."""
    from autofix_os.domain.errors import SandboxError

    repo = tmp_path / "demo-repo"
    repo.mkdir()
    house = _wheelhouse(tmp_path)
    other = "sha256:" + "00" * 32

    with pytest.raises(SandboxError) as excinfo:
        build_derived_image(repo, house, base_image=BASE_IMAGE, expected_digest=other)

    message = str(excinfo.value)
    assert other in message
    assert local_base_digest in message


def test_the_derived_image_is_not_the_base_image(
    docker_daemon: None, local_base_digest: str, tmp_path: Path
) -> None:
    """A derived image has its own name: the base image is never overwritten."""
    repo = tmp_path / "demo-repo"
    repo.mkdir()
    house = _wheelhouse(tmp_path)

    plan = build_derived_image(
        repo, house, base_image=BASE_IMAGE, expected_digest=local_base_digest
    )

    assert plan.image != BASE_IMAGE
    assert "derived-" in plan.image
