<div align="center">

# cloud-engineer-mcp

**One MCP endpoint for AWS, Azure, GCP and more, without flooding your agent's context.**

[![CI](https://github.com/anirudhbiyani/cloud-engineer-mcp/actions/workflows/ci.yml/badge.svg)](https://github.com/anirudhbiyani/cloud-engineer-mcp/actions/workflows/ci.yml)
[![Python](https://img.shields.io/badge/python-3.12%2B-blue.svg)](https://www.python.org/)
[![License: AGPL-3.0](https://img.shields.io/badge/license-AGPL--3.0-blue.svg)](LICENSE)
[![MCP](https://img.shields.io/badge/MCP-compatible-7c3aed.svg)](https://modelcontextprotocol.io)

</div>

`cloud-engineer-mcp` is a [Model Context Protocol](https://modelcontextprotocol.io) **gateway**. It sits between
your MCP client (Cursor, VS Code, Claude Desktop, or any HTTP client) and many backend MCP servers: the official
AWS, Azure and Google Cloud servers, plus optional Kubernetes, Cloudflare, DigitalOcean, GitHub, Microsoft Learn
and your own. Instead of passing all their tools to the agent, it exposes one meta-tool, `set_context`. It then
ranks every backend tool against the current task locally and returns only the top 15 or so (configurable).

> Stop drowning your agent in cloud tools. Surface the few it actually needs.

## The problem

Connect the official AWS, Azure and GCP MCP servers to Cursor or Claude Desktop, across a few accounts, and your
agent sees hundreds of tool definitions every turn. That spends thousands of tokens of context before the user
has typed anything, makes tool selection less accurate, and slows down every `tools/list` call.

## What it does

- **Discovers your accounts automatically.** It reads AWS profiles from `~/.aws/config` and checks each one with
  `aws sts get-caller-identity`. It finds enabled Azure subscriptions with `az account list` and active GCP projects
  with `gcloud projects list`. Accounts whose CLI is missing or not logged in are skipped.
- **Starts backend MCP servers for you.** It runs one AWS backend per valid profile
  (`awslabs.aws-iac-mcp-server` by default, plus any `extra_servers`) and one Azure backend per subscription
  (`@azure/mcp`). It runs one GCP backend (`@google-cloud/gcloud-mcp`), scoped to the first discovered project. Optional
  providers and remote HTTPS MCP servers can also be turned on (see [Backends](#backends)).
- **Namespaces every tool** as `<backend_id>__<tool>`, e.g. `aws_default__create_resource` or
  `az_<subscription>__storage_list`, and routes each call to the right backend.
- **Ranks tools locally.** By default it uses the `all-MiniLM-L6-v2` sentence-transformer (small, runs on your
  CPU, no API calls). A pure-Python BM25 ranker is also available and needs no model download.
- **Keeps related tools together.** After a successful call to one backend, all of that backend's tools get a score
  boost for the next few selections, so multi-step workflows keep their related tools.
- **Supports stdio and Streamable HTTP.** stdio is for local IDEs. HTTP (with bearer auth, per-IP rate limiting and
  health and metrics endpoints) is for remote deployments.
- **Can guard tool calls.** An opt-in policy engine provides allow and deny globs, per-pattern rate limits, a dry-run
  mode and a JSONL audit log.

<!-- demo.gif -->

## Try it in 60 seconds (no cloud credentials needed)

```bash
git clone https://github.com/anirudhbiyani/cloud-engineer-mcp.git
cd cloud-engineer-mcp
uv sync
uv run cloud-engineer-mcp demo --transport http     # MCP endpoint at http://127.0.0.1:8080/mcp
```

`demo` ignores `config.yml`, turns discovery off, and starts three mock backends (`aws_demo`, `az_demo`, `gcp_demo`)
that each expose seven fake tools. The gateway code it runs is the same code the real gateway runs. By default `demo`
uses **stdio**. Run that way in a plain terminal, it waits for JSON-RPC on stdin. Use `--transport http` to try it
with an HTTP client, or point your IDE's MCP config at `cloud-engineer-mcp demo`. See [docs/DEMO.md](docs/DEMO.md).

## Use it for real

1. Log in to the cloud CLIs you want discovered. You only need the ones you use:

   ```bash
   aws sso login --profile <profile>      # or aws configure
   az login
   gcloud auth login && gcloud config set project <project>
   ```

2. Create a config. `serve`, `check`, `discover`, `list-tools`, `install-backends` and `cursor-install` read
   `config.yml` by default, or the path in `-c` or `CLOUD_ENGINEER_MCP_CONFIG`:

   ```bash
   cp config.example.yml config.yml
   # set discovery.<provider>.enabled: false for clouds you don't use (faster startup)
   ```

3. Preview, then register with your IDE:

   ```bash
   uv run cloud-engineer-mcp discover            # show discovered accounts and the backends they become
   uv run cloud-engineer-mcp install-backends    # optional: pre-install AWS (uv) and Azure/GCP (npm) servers
   uv run cloud-engineer-mcp cursor-install      # writes .cursor/mcp.json (use --global for ~/.cursor/mcp.json)
   ```

Restart Cursor and ask it to _"deploy an S3 bucket with versioning"_. The agent calls `set_context`, and the next
`tools/list` returns the AWS tools that match, out of everything indexed across your clouds.

> `serve` exits with an error if discovery finds no valid account in any provider. This also happens when you
> have configured manual `backends:`, unless you set `discovery.enabled: false`.

## How tool selection works

1. The agent calls `set_context` with a description of the task. It can also pass optional hints:

   | Argument | Type | Effect |
   |---|---|---|
   | `context` | string (required) | What the agent is trying to do |
   | `cloud_providers` | array of `aws`, `azure`, `gcp`, `kubernetes`, `cloudflare`, `digitalocean` | Hard filter: tools from other providers are excluded |
   | `action` | string, e.g. `create` | Placed at the front of the query and given extra weight |
   | `resource_type` | string, e.g. `s3 bucket` | Placed at the front of the query and given extra weight |

2. On the next `tools/list`, the gateway builds a query from the context, the hints, and the names of recently
   called tools. It encodes that query and scores every indexed tool description: cosine similarity for the
   default embedding backend, or a BM25 score with `selector.backend: bm25`.
3. Each tool from a backend the agent called successfully gets a **+0.3** score boost for the next **3**
   `tools/list` calls (a "pin"). Both values are fixed in code.
4. It returns up to `top_k` tools whose score, including any pin boost, is at least `min_similarity`. The
   `set_context` tool is always added, so the response holds up to `top_k + 1` tools.
5. With the embedding backend, tool embeddings are computed once at startup and cached in
   `.cloud-engineer-mcp/embeddings_cache.npz`, relative to the working directory. The BM25 backend keeps no cache.

Selection makes no LLM calls. Things to know:

- Until `set_context` is called, `tools/list` returns the first `top_k` registered tools **unranked**.
- `set_context` does not send `tools/list_changed`. The client has to call `tools/list` again to see the new selection.
- If the embedding model fails to load, selection falls back to simple keyword matching, and `/health` reports
  `selector.model_loaded: false`. In that mode, pins and `min_similarity` are ignored.
- With BM25, a pin boost only helps tools that already match at least one word of the query.
- The cache is rebuilt when the set of tool names changes, but not when `selector.model_name` or a tool's description
  changes. In those cases, delete the cache file yourself.

## Backends

| Provider | Config key | Default | Backend(s) created | Auth |
|---|---|---|---|---|
| AWS | `discovery.aws` | on | One per valid profile (`aws_<profile>`), plus one per profile for each entry in `extra_servers` | `~/.aws/config` profile |
| Azure | `discovery.azure` | on | One per enabled subscription (`az_<sub>`) | `az login` |
| GCP | `discovery.gcp` | on | One backend (`gcp`), with `GCLOUD_PROJECT` set to the first active project | `gcloud auth login` |
| Kubernetes | `discovery.kubernetes` | off | One per kubeconfig context (`k8s_<ctx>`) | kubeconfig |
| Cloudflare | `discovery.cloudflare` | off | One | `CLOUDFLARE_API_TOKEN` |
| DigitalOcean | `discovery.digitalocean` | off | One | `DIGITALOCEAN_TOKEN` |
| Azure DevOps | `discovery.azure_devops` | off | One per organization (`ado_<org>`) | Azure DevOps login |
| Playwright | `discovery.playwright` | off | One | none |
| GitHub (remote) | `discovery.github_remote` | off | HTTPS to `api.githubcopilot.com/mcp` | `GITHUB_TOKEN` |
| Microsoft Learn (remote) | `discovery.microsoft_learn` | off | HTTPS, anonymous | none |
| AWS Knowledge (remote) | `discovery.aws_knowledge` | off | HTTPS, anonymous | none |
| AWS managed MCP (remote) | `discovery.aws_managed` | off | HTTPS | optional `token_env` |
| GCP managed MCP (remote) | `discovery.gcp_remote` | off | One per entry in `services` | `gcloud auth print-access-token`, re-minted when the backend returns 401 |

Other ways to add backends:

- **Manual backends.** List them under the top-level `backends:` key, either as stdio commands or as remote
  `transport: http` servers. Header values can use `${ENV_VAR}`. Set `auth_refresh_command` to have the gateway mint
  a token and mint a new one whenever the backend returns 401. A manual backend replaces a discovered one with the
  same ID. See [docs/REMOTE-MCP.md](docs/REMOTE-MCP.md).
- **Specialized AWS servers.** Add AWS Labs servers to `discovery.aws.extra_servers`, e.g. the Lambda, DynamoDB or
  Bedrock KB servers. See [docs/AWS-EXTRAS.md](docs/AWS-EXTRAS.md).
- **Plugins.** A third-party package can register a `BackendProvider` under the entry-point group
  `cloud_engineer_mcp.backend_providers`, and it is loaded at startup with no config change. Plugins run in-process
  with no sandbox. See [docs/PLUGINS.md](docs/PLUGINS.md) and [`examples/plugin-flyio`](examples/plugin-flyio).

Backend IDs are built from normalized account names. A name too long for its ID is cut and gets a short hash of
the full name, so `production-admin` becomes something like `aws_produ_1a2b`. Names that still normalize to the
same ID, such as `prod-a` and `prod.a`, each get their own hash suffix and a `discovery.backend_id_collision`
warning is logged. No account is dropped, and an account's ID doesn't depend on what else was discovered or in
what order, so policy globs keep pointing at the same account. A manual `backends:` entry with the same ID as a
discovered backend still replaces it.

At startup the gateway starts every enabled backend, up to 10 at a time, and indexes all of their tools.
Tool names longer than 40 characters are shortened, and a short hash is added so each name stays unique,
e.g. `ad30ed1__get_resource_schema_information`. Calls are routed by the gateway's registry, so shortened names
work like any other, and policy rules always match the full, unshortened `<backend_id>__<tool>`.

The gateway health-checks backends every 60s (every 120s for discovered remote backends) by calling `list_tools`.
A backend that fails the check is restarted with exponential backoff and jitter, at most 3 times over the life of
the gateway.

## Architecture

```
   MCP clients (Cursor, VS Code, Claude Desktop, HTTP)
                            │  stdio  or  Streamable HTTP (/mcp)
                            ▼
   ┌──────────────────────────────────────────────────────┐
   │  cloud-engineer-mcp gateway                          │
   │   ├─ Tool selector   (embeddings or BM25 + pinning)  │
   │   ├─ Tool registry   (<backend_id>__<tool>)          │
   │   ├─ Policy engine   (allow/deny, dry-run, audit)    │
   │   ├─ Session state   (context, pins, call history)   │
   │   └─ Backend manager (stdio subprocess / HTTPS,      │
   │                       health checks, restarts)       │
   └──────────────────────────────────────────────────────┘
       │              │              │            │
       ▼              ▼              ▼            ▼
   AWS MCP        Azure MCP      GCP MCP     k8s / Cloudflare / remote /
   (per profile)  (per sub)      (shared)    manual / plugin backends
```

More in [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

## Installation

> `cloud-engineer-mcp` is not on PyPI yet. Install it from source as shown here. Tagged releases also publish a
> multi-arch Docker image to GHCR.

Install [`uv`](https://docs.astral.sh/uv/), then:

```bash
git clone https://github.com/anirudhbiyani/cloud-engineer-mcp.git
cd cloud-engineer-mcp
uv sync                   # --extra dev for contributing, --extra otel for OpenTelemetry tracing
```

`uv sync` creates a virtualenv in `.venv`. Put `uv run` in front of commands, or run `source .venv/bin/activate`
first. The package also runs as a module: `python -m cloud_engineer_mcp`.

### Prerequisites

- Python **3.12+**
- [`uv`](https://docs.astral.sh/uv/), which also provides `uvx` for running the AWS backends
- AWS backends: the `aws` CLI v2
- Azure backends: Node.js 20+ (`npx`) and the `az` CLI
- GCP backends: Node.js 20+ (`npx`) and the `gcloud` CLI

You only need the tools for clouds you use. The gateway does not check for Node.js itself: if `az` or `gcloud` is
installed but Node.js is not, that backend fails when the gateway tries to start it.

## Configuration

All settings live in `config.yml`; start from [`config.example.yml`](config.example.yml). Any string value can use
`${ENV_VAR}`, which is filled in from the environment when the config loads.

| Setting | Default | Description |
|---|---|---|
| `selector.backend` | `embedding` | `embedding` (sentence-transformer) or `bm25` (no model download) |
| `selector.top_k` | `15` | Max backend tools per `tools/list`; `set_context` is always added on top |
| `selector.model_name` | `all-MiniLM-L6-v2` | Sentence-transformer model |
| `selector.min_similarity` | `0.15` | Minimum score, after pin boosts, for a tool to be returned. For `bm25` it applies to the raw BM25 score |
| `selector.cache_embeddings` | `true` | Keep tool embeddings between restarts |
| `selector.embedding_cache_path` | `.cloud-engineer-mcp/embeddings_cache.npz` | Cache file, relative to the working directory |
| `selector.context_max_tokens` | `512` | The selection query is cut to about 4× this many characters |
| `discovery.enabled` | `true` | Turns auto-discovery on or off for all providers |
| `discovery.<provider>.enabled` | see [Backends](#backends) | Turns one provider on or off |
| `discovery.aws.mcp_server` | `awslabs.aws-iac-mcp-server@latest` | Main AWS server started for each profile |
| `discovery.aws.extra_servers` | `[]` | More AWS Labs servers to start for each profile |
| `discovery.aws.exclude_profiles` / `azure.exclude_subscriptions` / `gcp.exclude_projects` | `[]` | Accounts to skip |
| `server.transports.http.host` / `port` | `127.0.0.1` / `8080` | HTTP bind address (**keep it on loopback unless you set an auth token**) |
| `server.transports.http.cors_origins` | `[]` | Browser origins allowed to call the gateway |
| `rate_limit.enabled` / `requests_per_minute` | `true` / `100` | Token-bucket rate limit per client IP on HTTP `/mcp` |
| `policy.*` | disabled | See [Policy](#policy) |
| `streaming.enabled` / `passthrough` / `heartbeat_interval_seconds` | `true` / `true` / `5.0` | Pass backend progress messages through and send heartbeats while a tool runs (only when the client sends a `progressToken`) |
| `sessions.persist` / `ttl_seconds` | `false` / `3600` | Save session context, pins and call history to `.cloud-engineer-mcp/sessions.json`. Only the stdio session is restored after a restart; HTTP clients get new session IDs and start fresh |
| `health.enabled` / `endpoint` | `true` / `/health` | Health routes |
| `logging.level` / `format` | `INFO` / `json` | Structured logs go to stderr (`format: console` for development) |

`server.transports.*.enabled` is not used. Only the `--transport` flag decides which transports run.

### Policy

The policy engine is off by default. When on, it checks every backend tool call (but not `set_context`):

```yaml
policy:
  enabled: true
  dry_run: false                # true: return "[dry-run] Would call ..." without calling the backend
  deny: ["*__delete_*"]         # fnmatch globs on <backend_id>__<tool> (never shortened); deny first
  allow: []                     # if not empty, only matching tools may be called
  rate_limits:
    - { pattern: "aws_*", per_minute: 30 }   # 30/min shared by ALL matching tools; dry-run calls count too
  audit:
    enabled: true
    path: .cloud-engineer-mcp/audit.log   # JSONL: ts, tool, session_id, decision, reason, matched_pattern
```

Denied tools still show up in `tools/list`; calls to them are refused. There is no built-in read-only mode. Write
deny globs to get one.

## CLI

Put `uv run` in front of each command, or activate the venv first. Global flags: `--version`, `-v`/`-vv` (INFO/DEBUG),
`-q` (ERROR only).

```
cloud-engineer-mcp serve [-t stdio|http|both] [-c config.yml] [--host H] [--port P] [--log-level L]
                                               # default transport: both (stdio + HTTP on 127.0.0.1:8080)
cloud-engineer-mcp demo [-t stdio|http|both]   # mock backends, no cloud setup (default: stdio)
cloud-engineer-mcp check                       # parse config.yml; print server name, model and manual backends
                                               # (no discovery, no connections)
cloud-engineer-mcp discover                    # show discovered accounts (secrets masked) and their backends
cloud-engineer-mcp list-tools                  # start all backends and list every namespaced tool
cloud-engineer-mcp install-backends            # uv tool install AWS server; npm install -g Azure/GCP packages
cloud-engineer-mcp cursor-install [-d DIR | --global]   # add or update the entry in .cursor/mcp.json
cloud-engineer-mcp plugins                     # list installed backend plugins
cloud-engineer-mcp eval [--backend embedding|bm25] [--keyword-only] [--threshold 0.85]
                                               # check selector recall; exits 1 if Recall@15 is below the threshold
```

### Environment variables

| Variable | Purpose |
|---|---|
| `CLOUD_ENGINEER_MCP_CONFIG` | Config file path |
| `CLOUD_ENGINEER_MCP_AUTH_TOKEN` | Bearer token for HTTP `/mcp`. **Required** when binding to a non-loopback host |
| `LOG_LEVEL` | Log level |
| `OTEL_EXPORTER_OTLP_ENDPOINT` | Turns on OpenTelemetry tracing over gRPC OTLP. Needs the `otel` extra |
| `OTEL_SERVICE_NAME`, `OTEL_SDK_DISABLED` | Standard OpenTelemetry settings |
| `CLOUDFLARE_API_TOKEN`, `DIGITALOCEAN_TOKEN`, `GITHUB_TOKEN` | Tokens for the optional providers (names can be changed with `token_env`) |

## IDE integration

### Cursor / VS Code

```bash
uv run cloud-engineer-mcp cursor-install            # ./.cursor/mcp.json; --global for ~/.cursor/mcp.json
```

This merges an entry that runs `<venv python> -m cloud_engineer_mcp serve --config <absolute path> --transport stdio`
into the file. To write the entry by hand (template: [`examples/cursor-config.json`](examples/cursor-config.json)),
use the absolute path to the entry point, because IDEs often launch with a minimal `PATH`:

```json
{
  "mcpServers": {
    "cloud-engineer-mcp": {
      "command": "/abs/path/to/cloud-engineer-mcp/.venv/bin/cloud-engineer-mcp",
      "args": ["serve", "--config", "/abs/path/to/config.yml", "--transport", "stdio"]
    }
  }
}
```

### Claude Desktop

There is no install command. Copy [`examples/claude-desktop-config.json`](examples/claude-desktop-config.json) into
your Claude Desktop config.

### Remote HTTP

The MCP endpoint is served at `/mcp`:

```json
{
  "mcpServers": {
    "cloud-engineer-mcp": {
      "url": "https://your-gateway.example.com/mcp",
      "transport": "streamable-http",
      "headers": { "Authorization": "Bearer <your-token>" }
    }
  }
}
```

⚠ **Set `CLOUD_ENGINEER_MCP_AUTH_TOKEN` and put the gateway behind TLS** whenever HTTP is reachable from other
machines. The gateway refuses to bind to a non-loopback host without the token. It holds delegated cloud
credentials, so treat it like the keys to your cloud accounts. See [SECURITY.md](SECURITY.md).

Know these before you share the gateway:

- Each HTTP client gets its own selection state (context, provider filter, pins and call history), keyed by its
  Streamable HTTP session ID. Idle sessions expire after `sessions.ttl_seconds` (1 hour by default). Policy rate
  limits are still shared by all clients.
- Auth and rate limiting cover only `/mcp`. `/health`, `/livez`, `/readyz` and `/metrics` need no token and show
  backend IDs and tool names. Restrict them at your proxy or network.
- Backend subprocesses inherit the gateway's **entire** environment, including `CLOUD_ENGINEER_MCP_AUTH_TOKEN`.

## Docker

```bash
cp config.example.yml config.yml        # compose mounts it read-only into the container
echo "CLOUD_ENGINEER_MCP_AUTH_TOKEN=$(openssl rand -hex 32)" > .env
docker compose up -d
```

The image runs `serve --transport http --host 0.0.0.0` and installs the exact dependency versions from `uv.lock`.
The gateway refuses to listen on `0.0.0.0` without a token, so `docker compose` stops with an error if
`CLOUD_ENGINEER_MCP_AUTH_TOKEN` is not set in your shell or `.env`. The port is published on `127.0.0.1` only.
Change that in `docker-compose.yml` if you need remote access, and put TLS in front.

The image includes the `aws`, `az` and `gcloud` CLIs, which discovery uses to find and validate accounts, along
with Node.js 22, `uv`/`uvx`, the embedding model and the OpenTelemetry extra. To leave out CLIs you don't need, set
build args such as `--build-arg INSTALL_AZURE_CLI=false` (also `INSTALL_AWS_CLI`, `INSTALL_GCLOUD`).

The compose file mounts `~/.aws`, `~/.azure` and `~/.config/gcloud` **read-only** under `/host`. On start, the
entrypoint copies them into the container's home directory, because the CLIs need to write token caches there.
Token refreshes inside the container never reach your host files, so log in on the host again when a session
expires, then restart the container. Arguments passed to the image go to `cloud-engineer-mcp` (e.g.
`docker run <image> discover`). The image's health check calls `/health`, so the container stays unhealthy until
at least one backend is ready.

## Observability

These endpoints exist only when HTTP is enabled (`--transport http` or `both`). The three health routes also need
`health.enabled` (the default); `/metrics` is always served:

- `/livez`: always returns 200 `{"status":"alive"}`.
- `/readyz` (also at `health.endpoint`, default `/health`): returns 200 when at least one backend is READY and 503
  otherwise. The JSON body has the version, uptime, each backend's status and tool count, `selector.model_loaded`
  and the number of active sessions.
- `/metrics`: returns JSON by default, or Prometheus text when you send `Accept: text/plain` (or
  `application/openmetrics-text`). Metric names: `cloud_engineer_mcp_uptime_seconds`,
  `cloud_engineer_mcp_tool_calls_total`, `cloud_engineer_mcp_tool_call_errors_total`,
  `cloud_engineer_mcp_tool_call_duration_seconds`, `cloud_engineer_mcp_tool_selection_seconds`, and
  `cloud_engineer_mcp_backend_restarts_total` (currently never incremented).
- **Tracing** (opt-in): install the `otel` extra and set `OTEL_EXPORTER_OTLP_ENDPOINT` (gRPC, e.g.
  `http://localhost:4317`). The gateway emits `tool_selection`, `tool_call` and `backend.start` spans.
- **Logs**: structured JSON (structlog) written to stderr.

## Measuring selection quality

`cloud-engineer-mcp eval` runs 72 labeled queries against a synthetic catalog of about 115 tools and reports
Recall@5/10/15/30, mean and median rank, and search p99. Measured results on this dataset:

| Mode | Recall@15 | Notes |
|---|---|---|
| `embedding` (default) | 100% | Query encoding about 7 ms median on an Apple Silicon Mac (MPS). The reported p99 includes the cold first query, which can take hundreds of ms |
| `bm25` | 97.2% | Search p99 well under 1 ms |
| `--keyword-only` | 97.2% | The fallback used when the model can't load. CI runs this with `--threshold 0.80` |

`scripts/benchmark_selector.py` times index builds and searches on synthetic catalogs of 50 to 500 tools. Run both
on your own hardware for latency numbers that apply to you.

## Known limitations

- **New backend tools need a restart.** The tool index is built once at startup, so tools that a backend adds
  later are not picked up.
- **A backend that fails at startup stays down.** Health checks and restarts only cover backends that reached
  READY.

## Stability

`cloud-engineer-mcp` is **beta** (version 1.0.0, unreleased on PyPI). The public interface, meaning the `set_context`
tool and the `<backend_id>__<tool>` naming, is meant to stay stable. The HTTP transport, `demo`, the metrics format
and selector defaults may change in 1.x. See [CHANGELOG.md](CHANGELOG.md).

## Why AGPL-3.0?

`cloud-engineer-mcp` is licensed under [AGPL-3.0-or-later](LICENSE). If you run it as a network service, the
license's network-use clause applies: you must make the improvements and modifications you deploy available under
the same license. We chose the AGPL so the project stays a healthy open commons and forks benefit everyone. Internal
use, agent integration, and use behind an authenticated boundary are all fine. If the AGPL doesn't fit your needs,
get in touch via [discussions](https://github.com/anirudhbiyani/cloud-engineer-mcp/discussions).

## Contributing

Contributions are welcome. See [CONTRIBUTING.md](CONTRIBUTING.md). Good first issues are tagged
[`good first issue`](https://github.com/anirudhbiyani/cloud-engineer-mcp/labels/good%20first%20issue).

## Security

Report vulnerabilities privately, following [SECURITY.md](SECURITY.md). Do not open public issues for
security-sensitive problems.

## License

[AGPL-3.0-or-later](LICENSE) © cloud-engineer-mcp contributors.
