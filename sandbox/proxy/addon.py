"""mitmproxy addon for agent sandbox credential injection and read-only guardrails."""

from __future__ import annotations

import hashlib
import json
import os
import posixpath
import re
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any, Generic, TypeVar
from urllib.parse import parse_qs, unquote, urlencode, urlparse, urlunparse

from botocore.auth import S3SigV4Auth, SigV4Auth
from botocore.awsrequest import AWSRequest
from botocore.credentials import Credentials
from mitmproxy import http

T = TypeVar("T")

DEFAULT_AWS_CREDS_FILE = Path(os.environ.get("SANDBOX_AWS_CREDS_FILE", "/run/sandbox/config/aws_creds.json"))
DEFAULT_EGRESS_MODE_FILE = Path(os.environ.get("SANDBOX_EGRESS_MODE_FILE", "/run/sandbox/config/egress_mode"))
DEFAULT_ALLOWLIST_DEFAULT_FILE = Path(
    os.environ.get("SANDBOX_ALLOWLIST_DEFAULT_FILE", "/run/sandbox/repo/allowlist.conf")
)
DEFAULT_ALLOWLIST_OVERRIDE_FILE = Path(
    os.environ.get("SANDBOX_ALLOWLIST_OVERRIDE_FILE", "/run/sandbox/config/allowlist.conf")
)
DEFAULT_ROUTES_DEFAULT_FILE = Path(
    os.environ.get("SANDBOX_ROUTES_DEFAULT_FILE", "/run/sandbox/repo/routes.json")
)
DEFAULT_ROUTES_OVERRIDE_FILE = Path(
    os.environ.get("SANDBOX_ROUTES_OVERRIDE_FILE", "/run/sandbox/config/routes.json")
)
DEFAULT_MCP_CONFIG_FILE = Path(os.environ.get("SANDBOX_MCP_CONFIG_FILE", "/run/sandbox/agents/mcp.json"))
DEFAULT_MCP_AUTH_DIR = Path(os.environ.get("SANDBOX_MCP_AUTH_DIR", "/run/sandbox/mcp-auth"))
DEFAULT_EGRESS_MODE = os.environ.get("SANDBOX_EGRESS_MODE", "read").strip().lower()

BUILTIN_ALLOWED_HOSTS = frozenset({"github.com", "api.github.com"})

AWS_ALLOWED_SERVICES = frozenset(
    {
        "sts",
        "s3",
        "logs",
        "ec2",
        "ecs",
        "eks",
        "lambda",
        "dynamodb",
        "athena",
        "glue",
        "cloudwatch",
        "monitoring",
        "iam",
        "rds",
        "sqs",
        "sns",
        "states",
        "batch",
        "sagemaker",
        "ecr",
        "kms",
        "events",
        "kinesis",
        "firehose",
    }
)

AWS_BLOCKED_HOST_MARKERS = (
    ".compute.",
    ".compute-1.",
    ".elb.",
    ".execute-api.",
    ".s3-website",
    ".lambda-url.",
)

AWS_DENIED_ACTIONS = frozenset(
    {
        "GetSecretValue",
        "GetParameter",
        "GetParameters",
        "GetParametersByPath",
        "GetSessionToken",
        "GetFederationToken",
        "GetAuthorizationToken",
        "GetPasswordData",
        "GetLoginProfile",
    }
)

AWS_READ_ONLY_PREFIXES = (
    "Describe",
    "List",
    "Get",
    "Head",
    "Filter",
    "Tail",
    "Lookup",
    "Search",
    "Check",
    "Test",
    "Verify",
    "Simulate",
    "Select",
    "Scan",
    "Query",
    "BatchGet",
    "AdminGet",
    "AdminList",
    "StartQuery",
    "StopQuery",
)

SIGV4_CRED_RE = re.compile(r"Credential=([^/]+)/\d{8}/([^/]+)/([^/]+)/aws4_request")
GRAPHQL_STRING_RE = re.compile(r'"(?:\\.|[^"\\])*"')
GRAPHQL_COMMENT_RE = re.compile(r"#[^\n]*")
GRAPHQL_MUTATION_RE = re.compile(r"\bmutation\b", re.IGNORECASE)


class _CachedFile(Generic[T]):
    """Live-reloaded config file with optional full-replacement override; fails closed on error."""

    def __init__(
        self,
        default: Path,
        parser: Callable[[str], T],
        empty: T,
        override: Path | None = None,
    ) -> None:
        self._default = default
        self._override = override
        self._parser = parser
        self._empty = empty
        self._key: tuple[str, float] | None = None
        self._value: T = empty

    def _active_path(self) -> Path | None:
        if self._override is not None and self._override.exists():
            return self._override
        if self._default.exists():
            return self._default
        return None

    def get(self) -> T:
        active = self._active_path()
        if active is None:
            self._key = None
            self._value = self._empty
            return self._empty
        try:
            key = (str(active), active.stat().st_mtime)
            if key != self._key:
                self._value = self._parser(active.read_text(encoding="utf-8"))
                self._key = key
        except Exception as exc:
            print(f"[sandbox-gateway] Failed to load {active}: {exc}", file=sys.stderr)
            self._key = None
            self._value = self._empty
            return self._empty
        return self._value


def _parse_json_dict(raw: str) -> dict[str, Any]:
    parsed = json.loads(raw)
    return parsed if isinstance(parsed, dict) else {}


def _parse_allowlist(raw: str) -> tuple[frozenset[str], tuple[str, ...]]:
    exact: set[str] = set()
    suffixes: list[str] = []
    for line in raw.splitlines():
        entry = line.split("#", 1)[0].strip().lower()
        if not entry:
            continue
        if entry.startswith("."):
            suffixes.append(entry)
        else:
            exact.add(entry)
    return frozenset(exact), tuple(suffixes)


def _parse_routes(raw: str) -> dict[str, dict[str, Any]]:
    data = _parse_json_dict(raw)
    return {
        host.strip().lower(): spec
        for host, spec in data.items()
        if isinstance(host, str) and isinstance(spec, dict)
    }


def _parse_mcp_remote_hosts(raw: str) -> dict[str, str]:
    data = _parse_json_dict(raw)
    hosts: dict[str, str] = {}
    for server in data.get("mcpServers", {}).values():
        if not isinstance(server, dict):
            continue
        args = server.get("args", [])
        if not isinstance(args, list) or "mcp-remote" not in args:
            continue
        for arg in args:
            if isinstance(arg, str) and arg.startswith(("https://", "http://")):
                hostname = (urlparse(arg).hostname or "").lower()
                if hostname:
                    hosts[hostname] = hashlib.md5(arg.encode("utf-8")).hexdigest()
                break
    return hosts


class SandboxGateway:
    def __init__(
        self,
        *,
        aws_creds_file: Path | None = None,
        egress_mode_file: Path | None = None,
        allowlist_default_file: Path | None = None,
        allowlist_override_file: Path | None = None,
        routes_default_file: Path | None = None,
        routes_override_file: Path | None = None,
        mcp_config_file: Path | None = None,
        mcp_auth_dir: Path | None = None,
        egress_mode: str | None = None,
    ) -> None:
        self._aws_creds = _CachedFile(
            default=aws_creds_file or DEFAULT_AWS_CREDS_FILE,
            parser=_parse_json_dict,
            empty={},
        )
        self._egress_mode_file = _CachedFile(
            default=egress_mode_file or DEFAULT_EGRESS_MODE_FILE,
            parser=lambda raw: raw.strip().lower(),
            empty="",
        )
        self._allowlist = _CachedFile(
            default=allowlist_default_file or DEFAULT_ALLOWLIST_DEFAULT_FILE,
            override=allowlist_override_file or DEFAULT_ALLOWLIST_OVERRIDE_FILE,
            parser=_parse_allowlist,
            empty=(frozenset(), ()),
        )
        self._routes = _CachedFile(
            default=routes_default_file or DEFAULT_ROUTES_DEFAULT_FILE,
            override=routes_override_file or DEFAULT_ROUTES_OVERRIDE_FILE,
            parser=_parse_routes,
            empty={},
        )
        self._mcp_hosts = _CachedFile(
            default=mcp_config_file or DEFAULT_MCP_CONFIG_FILE,
            parser=_parse_mcp_remote_hosts,
            empty={},
        )
        self._mcp_auth_dir = mcp_auth_dir or DEFAULT_MCP_AUTH_DIR
        self._mcp_token_cache: dict[str, tuple[float, str]] = {}
        self._egress_mode = (egress_mode or DEFAULT_EGRESS_MODE).strip().lower()

    def _get_effective_egress_mode(self) -> str:
        mode = self._egress_mode_file.get() or self._egress_mode
        # Normalize legacy names: hybrid -> read, strict -> allowlist
        if mode in ("read", "hybrid"):
            return "read"
        if mode in ("allowlist", "strict"):
            return "allowlist"
        return "read"
    def _load_mcp_token(self, url_hash: str) -> str:
        if not self._mcp_auth_dir.exists():
            return ""
        filename = f"{url_hash}_tokens.json"
        v1_path = self._mcp_auth_dir / "mcp-remote-v1" / filename
        if v1_path.exists():
            token_file = v1_path
        else:
            candidates = [
                child / filename
                for child in sorted(self._mcp_auth_dir.iterdir())
                if child.is_dir() and (child / filename).exists()
            ]
            if not candidates:
                return ""
            token_file = max(candidates, key=lambda p: p.stat().st_mtime)

        try:
            mtime = token_file.stat().st_mtime
            cached = self._mcp_token_cache.get(str(token_file))
            if cached and cached[0] == mtime:
                return cached[1]
            token = json.loads(token_file.read_text(encoding="utf-8")).get("access_token", "")
            if isinstance(token, str) and token:
                self._mcp_token_cache[str(token_file)] = (mtime, token)
                return token
        except Exception as exc:
            print(f"[sandbox-gateway] Failed to load {token_file}: {exc}", file=sys.stderr)
        return ""

    def _is_host_allowlisted(
        self,
        host: str,
        routes: dict[str, dict[str, Any]],
        mcp_hosts: dict[str, str],
    ) -> bool:
        if host in BUILTIN_ALLOWED_HOSTS or host in routes or host in mcp_hosts:
            return True
        exact, suffixes = self._allowlist.get()
        return host in exact or any(host.endswith(suffix) for suffix in suffixes)

    @staticmethod
    def _deny(flow: http.HTTPFlow, reason: str) -> None:
        flow.response = http.Response.make(
            403,
            f"Sandbox Gateway Access Denied: {reason}\n".encode(),
            {"Content-Type": "text/plain; charset=utf-8"},
        )

    @staticmethod
    def _normalize_path(raw_path: str) -> str:
        decoded = unquote(raw_path.split("?", 1)[0])
        normalized = posixpath.normpath(decoded)
        return re.sub(r"^/+", "/", normalized).lower()

    def _handle_route(self, flow: http.HTTPFlow, host: str, route: dict[str, Any]) -> None:
        blocked = route.get("blocked_prefixes")
        if isinstance(blocked, list) and blocked:
            path = self._normalize_path(flow.request.path)
            if path.startswith(tuple(str(p).lower() for p in blocked)):
                self._deny(flow, f"Blocked path on {host}: {path}")
                return

        env_name = route.get("env", "")
        if not isinstance(env_name, str) or not env_name:
            return

        key = os.environ.get(env_name, "")
        if not key:
            self._deny(flow, f"{env_name} is not configured on gateway")
            return

        headers = route.get("headers")
        if isinstance(headers, dict):
            for header_name, template in headers.items():
                if isinstance(header_name, str) and isinstance(template, str):
                    flow.request.headers[header_name] = template.replace("${value}", key)

        replace_header = route.get("replace_header")
        if isinstance(replace_header, str) and replace_header in flow.request.headers:
            flow.request.headers[replace_header] = key
        elif isinstance(replace_header, list):
            for h in replace_header:
                if isinstance(h, str) and h in flow.request.headers:
                    flow.request.headers[h] = key

        replace_query = route.get("replace_query")
        if isinstance(replace_query, str) and replace_query:
            parsed = urlparse(flow.request.url)
            qs = parse_qs(parsed.query, keep_blank_values=True)
            if replace_query in qs:
                qs[replace_query] = [key]
                flow.request.url = urlunparse(parsed._replace(query=urlencode(qs, doseq=True)))

    @staticmethod
    def _is_github_graphql_read_only(body: bytes | None) -> bool:
        """Stopgap proxy guardrail for broad gh auth tokens; remove if replaced by a read-only PAT."""
        if not body:
            return False
        try:
            payload = json.loads(body.decode("utf-8"))
        except Exception:
            return False
        if not isinstance(payload, dict):
            return False
        query = payload.get("query")
        if not isinstance(query, str) or not query.strip():
            return False
        cleaned = GRAPHQL_STRING_RE.sub('""', GRAPHQL_COMMENT_RE.sub("", query))
        return bool(cleaned.strip()) and GRAPHQL_MUTATION_RE.search(cleaned) is None

    def _handle_github(self, flow: http.HTTPFlow, host: str) -> None:
        method = flow.request.method.upper()
        path = self._normalize_path(flow.request.path)

        if host == "api.github.com":
            if method in ("GET", "HEAD", "OPTIONS"):
                pass
            elif method == "POST" and path == "/graphql" and self._is_github_graphql_read_only(flow.request.raw_content):
                pass
            else:
                self._deny(flow, f"GitHub API is read-only ({method} {path} blocked)")
                return
        elif host == "github.com":
            if method in ("GET", "HEAD") or (method == "POST" and path.endswith("/git-upload-pack")):
                pass
            else:
                self._deny(flow, f"GitHub git/web writes are blocked ({method} {path})")
                return

        token = os.environ.get("GH_TOKEN", "")
        if token:
            flow.request.headers["authorization"] = f"Bearer {token}"

    def _handle_mcp_oauth(self, flow: http.HTTPFlow, host: str, url_hash: str) -> None:
        token = self._load_mcp_token(url_hash)
        if not token:
            self._deny(flow, f"MCP OAuth token missing on gateway for {host} (authenticate on host first)")
            return
        flow.request.headers["authorization"] = f"Bearer {token}"

    @staticmethod
    def _is_aws_read_only(flow: http.HTTPFlow) -> tuple[bool, str]:
        """Stopgap proxy guardrail for elevated AWS SSO roles; remove once backed by a ReadOnly IAM role."""
        method = flow.request.method.upper()
        if method in ("GET", "HEAD"):
            for action in parse_qs(urlparse(flow.request.url).query).get("Action", []):
                if action in AWS_DENIED_ACTIONS:
                    return False, f"AWS secret-read Action blocked: {action}"
            return True, ""

        if method != "POST":
            return False, f"HTTP method {method} blocked on AWS"

        amz_target = flow.request.headers.get("x-amz-target", "")
        if amz_target:
            op = amz_target.split(".")[-1]
            if op in AWS_DENIED_ACTIONS:
                return False, f"AWS secret-read operation blocked: {amz_target}"
            if op.startswith(AWS_READ_ONLY_PREFIXES):
                return True, ""
            return False, f"AWS target operation blocked: {amz_target}"

        content_type = flow.request.headers.get("content-type", "")
        if "application/x-www-form-urlencoded" in content_type:
            actions = parse_qs(flow.request.get_text(strict=False) or "").get("Action", [])
        else:
            actions = parse_qs(urlparse(flow.request.url).query).get("Action", [])

        if any(a in AWS_DENIED_ACTIONS for a in actions):
            return False, f"AWS secret-read Action blocked: {actions}"
        if actions and all(a.startswith(AWS_READ_ONLY_PREFIXES) for a in actions):
            return True, ""
        return False, f"Non-read-only AWS POST request blocked ({actions or 'unknown'})"

    def _handle_aws(self, flow: http.HTTPFlow, host: str) -> None:
        if any(marker in host for marker in AWS_BLOCKED_HOST_MARKERS):
            self._deny(flow, f"AWS user-hosted endpoint blocked: {host}")
            return

        match = SIGV4_CRED_RE.search(flow.request.headers.get("authorization", ""))
        if not match:
            self._deny(flow, "Missing or unsupported AWS SigV4 Authorization header")
            return

        placeholder_key, region, service = match.groups()
        if service not in AWS_ALLOWED_SERVICES:
            self._deny(flow, f"AWS service not allowlisted: {service}")
            return

        allowed, reason = self._is_aws_read_only(flow)
        if not allowed:
            self._deny(flow, reason)
            return

        all_creds = self._aws_creds.get()
        if not all_creds:
            self._deny(
                flow,
                "AWS forwarding is disabled on gateway. Run 'sandbox aws on [profile]' on host to enable.",
            )
            return

        profile = placeholder_key.removeprefix("profile:") if placeholder_key.startswith("profile:") else "default"
        # Support single-profile mapping: if requested profile is default or not found, fall back to the single loaded profile
        profile_creds = all_creds.get(profile)
        if not isinstance(profile_creds, dict):
            if len(all_creds) == 1:
                profile_creds = next(iter(all_creds.values()))
            else:
                self._deny(
                    flow,
                    f"AWS profile '{profile}' has no active credentials on gateway (run: sandbox aws on {profile})",
                )
                return

        creds = Credentials(
            access_key=profile_creds["AccessKeyId"],
            secret_key=profile_creds["SecretAccessKey"],
            token=profile_creds.get("SessionToken"),
        )

        # Sign only stable end-to-end headers so proxy/HTTP2 framing cannot invalidate SigV4
        sign_headers: dict[str, str] = {"host": host}
        for k, v in flow.request.headers.items():
            kl = k.lower()
            if kl in ("content-type", "content-md5") or (
                kl.startswith("x-amz-")
                and kl not in ("x-amz-date", "x-amz-security-token", "x-amz-content-sha256")
            ):
                sign_headers[kl] = v

        aws_req = AWSRequest(
            method=flow.request.method,
            url=flow.request.url,
            data=flow.request.raw_content,
            headers=sign_headers,
        )
        signer_cls = S3SigV4Auth if service == "s3" else SigV4Auth
        signer_cls(creds, service, region).add_auth(aws_req)

        for k in list(flow.request.headers.keys()):
            if k.lower() in ("authorization", "x-amz-date", "x-amz-security-token", "x-amz-content-sha256"):
                del flow.request.headers[k]

        for k, v in aws_req.headers.items():
            if k.lower() != "host":
                flow.request.headers[k] = v

    def request(self, flow: http.HTTPFlow) -> None:
        host = flow.request.pretty_host.lower()
        routes = self._routes.get()
        mcp_hosts = self._mcp_hosts.get()

        if host in routes:
            self._handle_route(flow, host, routes[host])
        elif host in ("api.github.com", "github.com"):
            self._handle_github(flow, host)
        elif host.endswith(".amazonaws.com"):
            self._handle_aws(flow, host)
        elif host in mcp_hosts:
            self._handle_mcp_oauth(flow, host, mcp_hosts[host])
        elif not self._is_host_allowlisted(host, routes, mcp_hosts):
            method = flow.request.method.upper()
            effective_mode = self._get_effective_egress_mode()
            if effective_mode == "allowlist":
                self._deny(flow, f"host not allowlisted: {host}")
            elif method not in ("GET", "HEAD", "OPTIONS"):
                self._deny(flow, f"write method {method} blocked on unlisted host: {host}")

    def responseheaders(self, flow: http.HTTPFlow) -> None:
        # mitmproxy buffers whole bodies by default; clients time out on long SSE replies.
        if "text/event-stream" in flow.response.headers.get("content-type", ""):
            flow.response.stream = True


addons = [SandboxGateway()]
