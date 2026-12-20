FROM python:3.12-slim

WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    curl \
    git \
    unzip \
    && rm -rf /var/lib/apt/lists/*

# Install Node.js (for GCP gcloud-mcp)
RUN curl -fsSL https://deb.nodesource.com/setup_22.x | bash - \
    && apt-get install -y nodejs \
    && rm -rf /var/lib/apt/lists/*

# Install uv (for AWS MCP servers)
RUN curl -LsSf https://astral.sh/uv/install.sh | sh \
    && ln -s /root/.local/bin/uv /usr/local/bin/uv \
    && ln -s /root/.local/bin/uvx /usr/local/bin/uvx

# Cloud CLIs. Discovery uses them to find and validate accounts, and the backend
# MCP servers call them. Build with --build-arg INSTALL_<NAME>=false to leave one out.
ARG INSTALL_AWS_CLI=true
ARG INSTALL_AZURE_CLI=true
ARG INSTALL_GCLOUD=true

RUN if [ "$INSTALL_AWS_CLI" = "true" ]; then \
        curl -fsSL "https://awscli.amazonaws.com/awscli-exe-linux-$(uname -m).zip" -o /tmp/awscli.zip \
        && unzip -q /tmp/awscli.zip -d /tmp \
        && /tmp/aws/install \
        && rm -rf /tmp/aws /tmp/awscli.zip; \
    fi

RUN if [ "$INSTALL_AZURE_CLI" = "true" ]; then \
        UV_TOOL_DIR=/opt/uv-tools UV_TOOL_BIN_DIR=/usr/local/bin \
        uv tool install --no-cache --python python3.12 azure-cli; \
    fi

RUN if [ "$INSTALL_GCLOUD" = "true" ]; then \
        case "$(uname -m)" in aarch64) arch=arm ;; *) arch=x86_64 ;; esac \
        && curl -fsSL "https://dl.google.com/dl/cloudsdk/channels/rapid/downloads/google-cloud-cli-linux-${arch}.tar.gz" \
            | tar -xz -C /opt \
        && /opt/google-cloud-sdk/install.sh --quiet --usage-reporting=false --path-update=false \
        && ln -s /opt/google-cloud-sdk/bin/gcloud /usr/local/bin/gcloud; \
    fi

# Install the exact dependency versions from uv.lock (runtime + OpenTelemetry
# tracing only; dev tooling like ruff/mypy/pytest is intentionally excluded).
# Installing from the lockfile keeps the image from picking up incompatible
# new major versions (e.g. mcp 2.x).
COPY pyproject.toml uv.lock ./
RUN uv export --frozen --no-emit-project --extra otel -o /tmp/requirements.txt && \
    uv pip install --system --no-cache -r /tmp/requirements.txt

# Pre-download the embedding model
RUN python -c "from sentence_transformers import SentenceTransformer; SentenceTransformer('all-MiniLM-L6-v2')"

# Install cloud-engineer-mcp itself. README.md and LICENSE are required by the
# build backend: pyproject.toml declares `readme = "README.md"` and
# `license-files = ["LICENSE"]`, so they must be present when hatchling builds the wheel.
COPY README.md LICENSE ./
COPY src/ src/
RUN uv pip install --system --no-cache --no-deps .

# Default config
COPY config.example.yml config.yml

EXPOSE 8080

HEALTHCHECK --interval=30s --timeout=5s --retries=3 \
    CMD curl -f http://localhost:8080/health || exit 1

# The entrypoint copies read-only credential mounts from /host into writable
# locations, then runs `python -m cloud_engineer_mcp <args>`.
COPY docker-entrypoint.sh /usr/local/bin/docker-entrypoint.sh
ENTRYPOINT ["/usr/local/bin/docker-entrypoint.sh"]
CMD ["serve", "--transport", "http", "--host", "0.0.0.0"]
