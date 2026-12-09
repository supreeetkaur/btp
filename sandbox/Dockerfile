# Image for the Docker sandbox. Build it once with:  python -m sandbox build
# Small on purpose: Python and git, nothing that talks to the network on its own.
# If apt cannot download git on your network, build from the full image, which already has git:
#   python -m sandbox build --base python:3.12
ARG BASE=python:3.12-slim
FROM ${BASE}

RUN command -v git >/dev/null || (apt-get update \
 && apt-get install -y --no-install-recommends git \
 && rm -rf /var/lib/apt/lists/*) \
 && git config --system --add safe.directory /work

# The work folder is mounted here at run time. Nothing else from the host is visible.
WORKDIR /work
ENV HOME=/tmp \
    PYTHONDONTWRITEBYTECODE=1

LABEL org.opencontainers.image.title="btp-sandbox" \
      org.opencontainers.image.description="Isolated runner for coding-agent commands (no network, read-only system)"
