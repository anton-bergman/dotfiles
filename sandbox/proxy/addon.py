"""mitmproxy addon for agent sandbox credential injection and read-only guardrails."""

from __future__ import annotations

import json
import os
import re
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urlparse, urlunparse

from botocore.auth import SigV4Auth
from botocore.awsrequest import AWSRequest
from botocore.credentials import Credentials
from mitmproxy import http

AWS_CREDS_FILE = Path(os.environ.get("SANDBOX_AWS_CREDS_FILE", "/run/sandbox/aws_creds.json"))

LITELLM_BLOCKED_PREFIXES = (
    "/key",
    "/user",
    "/team",
    "/organization",
    "/spend",
    "/global",
    "/config",
    "/cache",
    "/db",
    "/credentials",
    "/guardrails",
    "/ui",
    "/swagger",
    "/openapi",
    "/litellm/key",
    "/litellm/user",
    "/litellm/team",
    "/litellm/organization",
    "/litellm/spend",
    "/litellm/global",
    "/litellm/config",
    "/litellm/cache",
    "/litellm/db",
    "/litellm/credentials",
    "/litellm/guardrails",
    "/litellm/ui",
    "/litellm/swagger",
    "/litellm/openapi",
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

SIGV4_CRED_RE = re.compile(
    r"Credential=([^/]+)/\d{8}/([^/]+)/([^/]+)/aws4_request"
)


class SandboxGateway:
    def __init__(self) -> None:
        self._aws_cache: dict[str, dict[str, str]] = {}
        self._aws_mtime: float = 0.0

    def _load_aws_creds(self) -> dict[str, dict[str, str]]:
        if not AWS_CREDS_FILE.exists():
            return {}
        try:
            mtime = AWS_CREDS_FILE.stat().st_mtime
            if mtime != self._aws_mtime:
                self._aws_cache = json.loads(AWS_CREDS_FILE.read_text(encoding="utf-8"))
                self._aws_mtime = mtime
        except Exception:
            return {}
        return self._aws_cache

    @staticmethod
    def _deny(flow: http.HTTPFlow, reason: str) -> None:
        flow.response = http.Response.make(
            403,
            f"Sandbox Gateway Access Denied: {reason}\n".encode(),
            {"Content-Type": "text/plain; charset=utf-8"},
        )

    def _handle_litellm(self, flow: http.HTTPFlow) -> None:
        path = flow.request.path.split("?", 1)[0]
        if path.startswith(LITELLM_BLOCKED_PREFIXES):
            self._deny(flow, f"LiteLLM admin path blocked: {path}")
            return

        key = os.environ.get("SELLPY_AI_GATEWAY_KEY", "")
        if not key:
            self._deny(flow, "SELLPY_AI_GATEWAY_KEY is not configured on gateway")
            return

        flow.request.headers["authorization"] = f"Bearer {key}"
        flow.request.headers["x-litellm-api-key"] = f"Bearer {key}"

    def _handle_google_genai(self, flow: http.HTTPFlow) -> None:
        key = os.environ.get("GOOGLE_GENAI_API_KEY", "")
        if not key:
            self._deny(flow, "GOOGLE_GENAI_API_KEY is not configured on gateway")
            return

        if "x-goog-api-key" in flow.request.headers:
            flow.request.headers["x-goog-api-key"] = key

        parsed = urlparse(flow.request.url)
        qs = parse_qs(parsed.query, keep_blank_values=True)
        if "key" in qs:
            qs["key"] = [key]
            new_query = urlencode(qs, doseq=True)
            flow.request.url = urlunparse(parsed._replace(query=new_query))

    def _handle_github(self, flow: http.HTTPFlow, host: str) -> None:
        method = flow.request.method.upper()
        path = flow.request.path.split("?", 1)[0]

        if host == "api.github.com":
            if method not in ("GET", "HEAD", "OPTIONS"):
                self._deny(flow, f"GitHub API is read-only ({method} {path} blocked)")
                return
        elif host == "github.com":
            if method in ("GET", "HEAD"):
                pass
            elif method == "POST" and path.endswith("/git-upload-pack"):
                pass
            else:
                self._deny(flow, f"GitHub git/web writes are blocked ({method} {path})")
                return

        token = os.environ.get("GH_TOKEN", "")
        if token:
            flow.request.headers["authorization"] = f"Bearer {token}"

    @staticmethod
    def _is_aws_read_only(flow: http.HTTPFlow) -> tuple[bool, str]:
        method = flow.request.method.upper()
        if method in ("GET", "HEAD"):
            return True, ""

        if method != "POST":
            return False, f"HTTP method {method} blocked on AWS"

        amz_target = flow.request.headers.get("x-amz-target", "")
        if amz_target:
            op = amz_target.split(".")[-1]
            if op.startswith(AWS_READ_ONLY_PREFIXES):
                return True, ""
            return False, f"AWS target operation blocked: {amz_target}"

        content_type = flow.request.headers.get("content-type", "")
        if "application/x-www-form-urlencoded" in content_type:
            body_qs = parse_qs(flow.request.get_text(strict=False) or "")
            actions = body_qs.get("Action", [])
            if actions and all(a.startswith(AWS_READ_ONLY_PREFIXES) for a in actions):
                return True, ""
            return False, f"AWS Query Action blocked: {actions or 'unknown'}"

        query_qs = parse_qs(urlparse(flow.request.url).query)
        actions = query_qs.get("Action", [])
        if actions and all(a.startswith(AWS_READ_ONLY_PREFIXES) for a in actions):
            return True, ""

        return False, "Non-read-only AWS POST request blocked"

    def _handle_aws(self, flow: http.HTTPFlow, host: str) -> None:
        auth_header = flow.request.headers.get("authorization", "")
        match = SIGV4_CRED_RE.search(auth_header)
        if not match:
            self._deny(flow, "Missing or unsupported AWS SigV4 Authorization header")
            return

        placeholder_key, region, service = match.groups()
        allowed, reason = self._is_aws_read_only(flow)
        if not allowed:
            self._deny(flow, reason)
            return

        profile = placeholder_key.removeprefix("profile:") if placeholder_key.startswith("profile:") else "default"
        creds_map = self._load_aws_creds()
        profile_creds = creds_map.get(profile)
        if not profile_creds:
            self._deny(flow, f"AWS profile '{profile}' has no active credentials on gateway (run: sandbox aws-refresh {profile})")
            return

        creds = Credentials(
            access_key=profile_creds["AccessKeyId"],
            secret_key=profile_creds["SecretAccessKey"],
            token=profile_creds.get("SessionToken"),
        )

        # Strip old signature headers before re-signing
        sign_headers: dict[str, str] = {}
        for k, v in flow.request.headers.items():
            kl = k.lower()
            if kl in ("authorization", "x-amz-date", "x-amz-security-token", "x-amz-content-sha256", "content-length"):
                continue
            sign_headers[k] = v
        sign_headers["host"] = host

        aws_req = AWSRequest(
            method=flow.request.method,
            url=flow.request.url,
            data=flow.request.raw_content,
            headers=sign_headers,
        )
        SigV4Auth(creds, service, region).add_auth(aws_req)

        for k in list(flow.request.headers.keys()):
            if k.lower() in ("authorization", "x-amz-date", "x-amz-security-token", "x-amz-content-sha256"):
                del flow.request.headers[k]
        for k, v in aws_req.headers.items():
            flow.request.headers[k] = v

    def request(self, flow: http.HTTPFlow) -> None:
        host = flow.request.pretty_host.lower()

        if host == "ai-gateway.sellpy.net":
            self._handle_litellm(flow)
        elif host == "generativelanguage.googleapis.com":
            self._handle_google_genai(flow)
        elif host in ("api.github.com", "github.com"):
            self._handle_github(flow, host)
        elif host.endswith(".amazonaws.com"):
            self._handle_aws(flow, host)


addons = [SandboxGateway()]
