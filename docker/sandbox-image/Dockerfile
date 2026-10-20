# The sandbox image AutoFix OS runs repository-controlled work in.
#
# It carries the scanner tools as well as the interpreter, so a scan or a
# rescan that runs inside the container is a real run of the operator's
# tools. A tool that the image does not carry is reported as unavailable,
# never as a clean result.
#
# Build it once:
#
#     docker build -t autofix-sandbox:scanner-tools docker/sandbox-image
#
# The image name is the default of `sandbox.docker_image`. The preflight is
# fail-closed on a missing image, so repair refuses until it is built.

FROM python:3.11-slim

# The scanner tools of the validated matrix, plus pytest: the suite that
# judges a repair patch runs inside this image. The operator may still point
# a tool elsewhere with `scanners.tool_paths`; a tool that is neither in this
# image nor on the host is reported as unavailable.
RUN pip install --no-cache-dir \
        ruff \
        mypy \
        bandit \
        detect-secrets \
        pip-audit \
        pytest

# The container runs as a non-root user (the broker passes `--user 1000:1000`).
RUN useradd --create-home --uid 1000 autofix

# The root filesystem is read-only and only /tmp and /var/tmp are writable
# tmpfs mounts, so the tools' caches go there.
ENV HOME=/tmp \
    XDG_CACHE_HOME=/tmp/.cache \
    PIP_CACHE_DIR=/tmp/.cache/pip \
    PYTHONDONTWRITEBYTECODE=1

WORKDIR /workspace
