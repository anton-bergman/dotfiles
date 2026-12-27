# Sandbox

An isolated Docker + `mitmproxy` runtime for AI coding agents (`pi`, `opencode`, `claude`, `bash`).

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

Private directories are not a security boundary. Keep the host launcher and its helpers outside writable sandbox mounts, or mount their directory read-only in the perimeter.

| Surface | Allowed | Blocked (`403` / Kernel) |
| :--- | :--- | :--- |
| **Filesystem** | Paths in `perimeter.conf` (`~/dev:rw`, `~/playground:rw`, `~/dotfiles:rw`, `~/dotfiles/sandbox:ro`). | `~/.ssh`, `~/.aws`, `~/.gnupg`, `~/.mcp-auth`, host auth caches, Docker socket. |
| **API Routes** | Hosts in `routes.json` (keys injected on wire). | Paths matching `blocked_prefixes`. |
| **GitHub** | Read-only REST, read-only GraphQL (`POST /graphql` without `mutation`), `git clone`/`fetch`. | All remote writes (`git push`, mutating REST/GraphQL) and SSH remotes. |
| **AWS** | Read-only actions (`Describe*`, `List*`, `Get*`, `Query`, `Scan`, etc.) on `AWS_ALLOWED_SERVICES` (`proxy/addon.py`), re-signed via SigV4/S3SigV4 when active. | Writes, `ssm`, `secretsmanager`, user-hosted subdomains (`.compute.`, `.elb.`, `.execute-api.`), secret reads (`GetSecretValue`, etc.), or when disabled via `sandbox aws off`. |
| **Egress** | `read` (default): `GET`/`HEAD`/`OPTIONS` anywhere + `allowlist.conf`. `allowlist`: `allowlist.conf` only. | Unlisted `POST`/`PUT`/`PATCH`/`DELETE` (`read`), all unlisted hosts (`allowlist`), and direct non-proxy traffic. |

---

## Configuration & Extending

Tracked defaults live in `sandbox/`. Creating the same filename in `~/.config/sandbox/` **replaces** the tracked default completely (one effective file per setting):

- `sandbox/perimeter.conf` — mounted host directories (`<path>:<ro|rw>`). Run `sandbox up` after changes.
- `sandbox/allowlist.conf` — allowed outbound hosts/suffixes (reloads live on save).
- `sandbox/routes.json` — declarative secret-injected hosts (auto-allowlisted; run `sandbox up` for new env vars).

**Route credentials:** Before running `sandbox up` or `sandbox rebuild`, export every variable named by `env` in the active `routes.json` in your host shell. If any variable is blank or missing, startup stops before Colima or Docker and lists the missing names, not their values. Only the gateway receives the real credentials; the agent receives placeholders.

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

**Env knobs:** `SANDBOX_EGRESS_MODE=read|allowlist` (default `read`), `SANDBOX_COLIMA_{CPU,MEMORY,DISK}` (macOS).
**Python `.venv`:** `UV_PROJECT_ENVIRONMENT=.venv-linux` keeps Linux virtualenvs separate from macOS `.venv`.

### Private directories

Keep source and lockfiles shared. Give generated directories like `node_modules`, `dist`, or `target` separate Linux storage so sandbox builds don’t overwrite your macOS files.

```sh
cd ~/dev/eMLie
sandbox private-dir add frontend/node_modules frontend/dist
sandbox up
sandbox private-dir list
```

Run your normal install and build commands inside the sandbox. Registrations are stored locally in `~/.config/sandbox/private-dirs.json`.

Run `sandbox up` after adding or removing paths. It may stop active sessions. Removing a registration keeps the Linux volume.

---

## CLI

```text
sandbox up                                      Start Colima (if needed), gateway, and sandbox
sandbox down                                    Stop gateway and sandbox containers
sandbox rebuild                                 Rebuild images and recreate containers
sandbox private-dir <add|list|remove> [dir...]  Manage directories with Linux-only storage
sandbox status                                  Show engine, container, and security status
sandbox logs [service]                          Tail container logs (gateway | sandbox)
sandbox aws <on [profile] | off | status>       Control AWS credential forwarding to gateway
sandbox egress <read | allowlist | status>      Control outbound network egress policy
sandbox forward <container_port> [host_p]       Forward a sandbox port to 127.0.0.1 on demand
sandbox pi | opencode | claude | shell          Run agent or shell in current repo directory
```

---

## Honest Limitations

- **Writable `~/dev:rw`:** Agents can read project `.env` files and edit `.git/hooks/`. Review `git diff` before running host commands or committing.
- **Read-mode egress:** Open `GET` allows `pi-web-access`, but could leak small payloads via URL query params. Set `sandbox egress allowlist` (or `SANDBOX_EGRESS_MODE=allowlist`) for untrusted code.
- **MCP trust:** The sandbox does not police individual MCP tools—only register trusted MCPs in `agents/mcp.json`.
- **AWS defense-in-depth:** Pair `addon.py` with a dedicated AWS ReadOnly IAM role for cloud-enforced isolation.

---

## Tests

```bash
ruff check sandbox/proxy/addon.py sandbox/proxy/test_addon.py
PYTHONPATH=sandbox/proxy uv run --with pytest --with botocore --with mitmproxy pytest sandbox/proxy/test_addon.py -v
```
