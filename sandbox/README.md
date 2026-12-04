# Sandbox

An isolated Docker + `mitmproxy` runtime for AI coding agents (`pi`, `opencode`, `bash`).

One job: let agents work normally inside your repos while keeping API keys, AWS credentials, host secrets, and remote cloud/GitHub writes out of reach. Runs natively on macOS (Colima) and Linux (Docker).

---

## How It Works

```text
sandbox-agent (no internet route)  ──►  sandbox-gateway (mitmproxy + addon.py)  ──►  Internet
  - cap_drop: ALL, non-root               - Holds real keys in memory & STS creds
  - Placeholder credentials only          - Injects headers & re-signs AWS SigV4
  - $HOME matches host paths              - Enforces read-only & egress rules
```

---

## Quick Start

```bash
./install.sh sandbox          # symlink CLI once
sandbox up                    # start Colima (macOS), gateway, and sandbox
sandbox pi                    # launch pi in current repo (auto-matches $PWD)
```

Optional workflows:

```bash
aws sso login && sandbox aws-refresh default   # push AWS STS tokens to gateway live
sandbox forward 8000                           # http://127.0.0.1:8000 -> sandbox:8000 (Ctrl+C to stop)
```

_(Launching outside your perimeter starts in `$HOME` on the container volume; your host directory is not mounted.)_

---

## Security Policy

Two enforcement layers: **Docker runtime** (`compose.yaml`: mounts, `cap_drop: ALL`, `no-new-privileges`, 6 GB RAM / 4096 PIDs, `internal: true` network) and **Gateway proxy** (`proxy/addon.py`: HTTP inspection, secret injection, read-only rules).

| Surface        | Allowed                                                                                                                                            | Blocked (`403` / Kernel)                                                                                                                                                                           |
| :------------- | :------------------------------------------------------------------------------------------------------------------------------------------------- | :------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| **Filesystem** | Paths in `perimeter.conf` (`~/dev:rw`, `~/playground:rw`); dotfiles `:ro`.                                                                         | `~/.ssh`, `~/.aws`, `~/.gnupg`, `~/.mcp-auth`, host auth caches, Docker socket.                                                                                                                    |
| **API Routes** | Hosts in `routes.json` (keys injected on wire).                                                                                                    | Paths matching `blocked_prefixes`.                                                                                                                                                                 |
| **GitHub**     | Read-only REST, read-only GraphQL (`POST /graphql` without `mutation`), `git clone`/`fetch`.                                                       | All remote writes (`git push`, mutating REST/GraphQL) and SSH remotes.                                                                                                                             |
| **AWS**        | Read-only actions (`Describe*`, `List*`, `Get*`, `Query`, `Scan`, etc.) on `AWS_ALLOWED_SERVICES` (`proxy/addon.py`), re-signed via SigV4/S3SigV4. | Writes, `ssm`, `secretsmanager`, user-hosted subdomains (`.compute.`, `.elb.`, `.execute-api.`), and secret reads (`GetSecretValue`, `GetParameter*`, `GetSessionToken`, `GetAuthorizationToken`). |
| **Egress**     | `hybrid` (default): `GET`/`HEAD`/`OPTIONS` anywhere + `allowlist.conf`. `strict`: `allowlist.conf` only.                                           | Unlisted `POST`/`PUT`/`PATCH`/`DELETE` (`hybrid`), all unlisted hosts (`strict`), and direct non-proxy traffic.                                                                                    |

---

## Configuration & Extending

Tracked defaults live in `sandbox/`. Creating the same filename in `~/.config/sandbox/` **replaces** the tracked default completely (one effective file per setting):

- `sandbox/perimeter.conf` — mounted host directories (`<path>:<ro|rw>`). Run `sandbox up` after changes.
- `sandbox/allowlist.conf` — allowed outbound hosts/suffixes (reloads live on save).
- `sandbox/routes.json` — declarative secret-injected hosts (auto-allowlisted; run `sandbox up` for new env vars).

**Add a new LLM provider or API-keyed MCP** — add one block to `routes.json` (no code changes):

```json
{
  "api.anthropic.com": {
    "env": "ANTHROPIC_API_KEY",
    "headers": { "x-api-key": "${value}" }
  }
}
```

**Add a new MCP:** MCPs on `ai-gateway.sellpy.net/mcp` and `mcp-remote` OAuth MCPs in `agents/mcp.json` work automatically with zero sandbox changes. Unauthenticated remote HTTP MCPs only need their domain in `allowlist.conf`.

**Env knobs:** `SANDBOX_EGRESS_MODE=hybrid|strict` (default `hybrid`), `SANDBOX_COLIMA_{CPU,MEMORY,DISK}` (macOS).
**Python `.venv`:** `UV_PROJECT_ENVIRONMENT=.venv-linux` keeps Linux virtualenvs separate from macOS `.venv`.

---

## CLI

```text
sandbox up [--aws-profile <name>...]       Start Colima (macOS), gateway, and sandbox
sandbox down | rebuild | status | logs     Lifecycle and container inspection
sandbox aws-refresh <profile...>           Refresh AWS STS tokens in gateway live
sandbox forward <container_port> [host_p]  Forward a sandbox port to 127.0.0.1 on demand
sandbox pi | opencode | shell [--aws <p>]  Run agent or shell in current repo directory
```

---

## Honest Limitations

- **Writable `~/dev:rw`:** Agents can read project `.env` files and edit `.git/hooks/`. Review `git diff` before running host commands or committing.
- **Hybrid egress:** Open `GET` allows `pi-web-access`, but could leak small payloads via URL query params. Set `SANDBOX_EGRESS_MODE=strict` for untrusted code.
- **MCP trust:** The sandbox does not police individual MCP tools—only register trusted MCPs in `agents/mcp.json`.
- **AWS defense-in-depth:** Pair `addon.py` with a dedicated AWS ReadOnly IAM role for cloud-enforced isolation.

---

## Tests

```bash
ruff check sandbox/proxy/addon.py sandbox/proxy/test_addon.py
PYTHONPATH=sandbox/proxy uv run --with pytest --with botocore --with mitmproxy pytest sandbox/proxy/test_addon.py -v
```
