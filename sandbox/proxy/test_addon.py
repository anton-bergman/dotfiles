"""Offline unit and security regression tests for sandbox/proxy/addon.py."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from mitmproxy import http

from addon import SandboxGateway

DEFAULT_ROUTES: dict[str, Any] = {
    "ai-gateway.sellpy.net": {
        "env": "SELLPY_AI_GATEWAY_KEY",
        "headers": {
            "authorization": "Bearer ${value}",
            "x-litellm-api-key": "Bearer ${value}",
        },
        "blocked_prefixes": ["/key", "/user", "/config", "/ui", "/litellm/key"],
    },
    "generativelanguage.googleapis.com": {
        "env": "GOOGLE_GENAI_API_KEY",
        "replace_header": "x-goog-api-key",
        "replace_query": "key",
    },
}


def _make_flow(
    *,
    host: str,
    method: str = "GET",
    path: str = "/",
    headers: dict[str, str] | None = None,
    content: bytes = b"",
) -> Any:
    req_headers = http.Headers([(k.encode(), v.encode()) for k, v in (headers or {}).items()])
    url = f"https://{host}{path}"
    req = SimpleNamespace(
        pretty_host=host,
        method=method,
        path=path,
        url=url,
        headers=req_headers,
        raw_content=content,
        get_text=lambda strict=False: content.decode("utf-8", errors="replace"),
    )
    return SimpleNamespace(request=req, response=None)


def _make_gateway(
    tmp_path: Path,
    *,
    egress_mode: str = "hybrid",
    allowlist_lines: list[str] | None = None,
    allowlist_override_lines: list[str] | None = None,
    routes: dict[str, Any] | None = None,
    routes_override: dict[str, Any] | None = None,
    aws_creds: dict[str, dict[str, str]] | None = None,
    mcp_config: dict[str, Any] | None = None,
    mcp_tokens: dict[str, str] | None = None,
) -> SandboxGateway:
    aws_file = tmp_path / "aws_creds.json"
    aws_file.write_text(json.dumps(aws_creds or {}), encoding="utf-8")

    allowlist_default = tmp_path / "allowlist.default.conf"
    allowlist_default.write_text("\n".join(allowlist_lines or []), encoding="utf-8")
    allowlist_override = tmp_path / "allowlist.override.conf"
    if allowlist_override_lines is not None:
        allowlist_override.write_text("\n".join(allowlist_override_lines), encoding="utf-8")

    routes_default = tmp_path / "routes.default.json"
    routes_default.write_text(
        json.dumps(DEFAULT_ROUTES if routes is None else routes),
        encoding="utf-8",
    )
    routes_override_file = tmp_path / "routes.override.json"
    if routes_override is not None:
        routes_override_file.write_text(json.dumps(routes_override), encoding="utf-8")

    mcp_config_file = tmp_path / "mcp.json"
    mcp_config_file.write_text(json.dumps(mcp_config or {"mcpServers": {}}), encoding="utf-8")

    mcp_auth_dir = tmp_path / "mcp-auth"
    v1_dir = mcp_auth_dir / "mcp-remote-v1"
    v1_dir.mkdir(parents=True, exist_ok=True)
    for url, token in (mcp_tokens or {}).items():
        url_hash = hashlib.md5(url.encode("utf-8")).hexdigest()
        (v1_dir / f"{url_hash}_tokens.json").write_text(
            json.dumps({"access_token": token}),
            encoding="utf-8",
        )

    return SandboxGateway(
        aws_creds_file=aws_file,
        allowlist_default_file=allowlist_default,
        allowlist_override_file=allowlist_override,
        routes_default_file=routes_default,
        routes_override_file=routes_override_file,
        mcp_config_file=mcp_config_file,
        mcp_auth_dir=mcp_auth_dir,
        egress_mode=egress_mode,
    )


def test_egress_read_allows_get_and_blocks_post_on_unlisted_host(tmp_path: Path) -> None:
    gw = _make_gateway(tmp_path, egress_mode="read", allowlist_lines=["pypi.org"])

    get_flow = _make_flow(host="docs.python.org", method="GET", path="/3/")
    gw.request(get_flow)
    assert get_flow.response is None

    post_flow = _make_flow(host="evil.example.com", method="POST", path="/exfil", content=b"secret")
    gw.request(post_flow)
    assert post_flow.response is not None
    assert post_flow.response.status_code == 403

    allowed_post = _make_flow(host="pypi.org", method="POST", path="/simple")
    gw.request(allowed_post)
    assert allowed_post.response is None


def test_egress_allowlist_blocks_unlisted_get_and_allows_allowlisted_suffix(tmp_path: Path) -> None:
    gw = _make_gateway(tmp_path, egress_mode="allowlist", allowlist_lines=[".pythonhosted.org"])

    blocked = _make_flow(host="docs.python.org", method="GET", path="/3/")
    gw.request(blocked)
    assert blocked.response is not None
    assert blocked.response.status_code == 403

    allowed = _make_flow(host="files.pythonhosted.org", method="GET", path="/pkg.whl")
    gw.request(allowed)
    assert allowed.response is None


def test_allowlist_override_replaces_default_without_merging(tmp_path: Path) -> None:
    gw = _make_gateway(
        tmp_path,
        egress_mode="strict",
        allowlist_lines=["pypi.org"],
        allowlist_override_lines=["registry.npmjs.org"],
    )

    removed_default = _make_flow(host="pypi.org", method="GET", path="/")
    gw.request(removed_default)
    assert removed_default.response is not None
    assert removed_default.response.status_code == 403

    override_allowed = _make_flow(host="registry.npmjs.org", method="GET", path="/")
    gw.request(override_allowed)
    assert override_allowed.response is None


def test_declarative_route_supports_arbitrary_new_provider(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-real")
    gw = _make_gateway(
        tmp_path,
        egress_mode="strict",
        routes_override={
            "api.anthropic.com": {
                "env": "ANTHROPIC_API_KEY",
                "headers": {"x-api-key": "${value}"},
            }
        },
    )

    flow = _make_flow(host="api.anthropic.com", method="POST", path="/v1/messages")
    gw.request(flow)
    assert flow.response is None
    assert flow.request.headers["x-api-key"] == "sk-ant-real"

    # Overridden default route is no longer allowlisted in strict mode
    removed = _make_flow(host="ai-gateway.sellpy.net", method="POST", path="/mcp")
    gw.request(removed)
    assert removed.response is not None
    assert removed.response.status_code == 403


def test_google_genai_replaces_header_and_query_key(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("GOOGLE_GENAI_API_KEY", "real-google-key")
    gw = _make_gateway(tmp_path, egress_mode="strict")

    flow = _make_flow(
        host="generativelanguage.googleapis.com",
        method="POST",
        path="/v1beta/models:generateContent?key=placeholder",
        headers={"x-goog-api-key": "placeholder"},
    )
    gw.request(flow)
    assert flow.response is None
    assert flow.request.headers["x-goog-api-key"] == "real-google-key"
    assert "key=real-google-key" in flow.request.url


@pytest.mark.parametrize("bad_path", ["/key", "//key", "/./key", "/KEY/info", "/%6bey/new", "/v1/../key"])
def test_litellm_blocks_normalized_admin_paths(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    bad_path: str,
) -> None:
    monkeypatch.setenv("SELLPY_AI_GATEWAY_KEY", "real-litellm-key")
    gw = _make_gateway(tmp_path)

    flow = _make_flow(host="ai-gateway.sellpy.net", method="GET", path=bad_path)
    gw.request(flow)
    assert flow.response is not None
    assert flow.response.status_code == 403


def test_litellm_allows_mcp_and_injects_key(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SELLPY_AI_GATEWAY_KEY", "real-litellm-key")
    gw = _make_gateway(tmp_path)

    flow = _make_flow(
        host="ai-gateway.sellpy.net",
        method="POST",
        path="/mcp",
        content=b'{"jsonrpc":"2.0","method":"tools/call"}',
    )
    gw.request(flow)
    assert flow.response is None
    assert flow.request.headers["authorization"] == "Bearer real-litellm-key"
    assert flow.request.headers["x-litellm-api-key"] == "Bearer real-litellm-key"


def test_generic_mcp_oauth_discovers_host_and_injects_token(tmp_path: Path) -> None:
    mcp_url = "https://redash-mcp-worker.example.workers.dev/mcp"
    gw = _make_gateway(
        tmp_path,
        egress_mode="strict",
        mcp_config={
            "mcpServers": {
                "redash": {"command": "npx", "args": ["mcp-remote", mcp_url]},
            }
        },
        mcp_tokens={mcp_url: "real-redash-oauth-token"},
    )

    flow = _make_flow(host="redash-mcp-worker.example.workers.dev", method="POST", path="/mcp")
    gw.request(flow)
    assert flow.response is None
    assert flow.request.headers["authorization"] == "Bearer real-redash-oauth-token"


@pytest.mark.parametrize(
    "host,service",
    [
        ("ec2-1-2-3-4.compute-1.amazonaws.com", "ec2"),
        ("abc123.execute-api.eu-north-1.amazonaws.com", "execute-api"),
        ("my-alb-123.eu-north-1.elb.amazonaws.com", "ec2"),
        ("ssm.eu-north-1.amazonaws.com", "ssm"),
        ("secretsmanager.eu-north-1.amazonaws.com", "secretsmanager"),
    ],
)
def test_aws_blocks_attacker_subdomains_and_unlisted_services(
    tmp_path: Path,
    host: str,
    service: str,
) -> None:
    gw = _make_gateway(
        tmp_path,
        aws_creds={
            "default": {
                "AccessKeyId": "AKIAFAKEKEY123456789",
                "SecretAccessKey": "super-secret",
                "SessionToken": "session-tok",
            }
        },
    )
    flow = _make_flow(
        host=host,
        method="GET",
        path="/",
        headers={
            "authorization": (
                f"AWS4-HMAC-SHA256 Credential=profile:default/20260101/eu-north-1/{service}/aws4_request, "
                "SignedHeaders=host, Signature=deadbeef"
            )
        },
    )
    gw.request(flow)
    assert flow.response is not None
    assert flow.response.status_code == 403


@pytest.mark.parametrize(
    "service,headers,content",
    [
        ("sts", {"content-type": "application/x-www-form-urlencoded"}, b"Action=GetSessionToken"),
        ("sts", {"content-type": "application/x-www-form-urlencoded"}, b"Action=GetFederationToken"),
        ("ecr", {"x-amz-target": "AmazonEC2ContainerRegistry_V20150921.GetAuthorizationToken"}, b"{}"),
        ("iam", {"content-type": "application/x-www-form-urlencoded"}, b"Action=GetLoginProfile"),
    ],
)
def test_aws_blocks_secret_read_actions(
    tmp_path: Path,
    service: str,
    headers: dict[str, str],
    content: bytes,
) -> None:
    gw = _make_gateway(
        tmp_path,
        aws_creds={
            "default": {
                "AccessKeyId": "AKIAFAKEKEY123456789",
                "SecretAccessKey": "super-secret",
                "SessionToken": "session-tok",
            }
        },
    )
    req_headers = {
        **headers,
        "authorization": (
            f"AWS4-HMAC-SHA256 Credential=profile:default/20260101/eu-north-1/{service}/aws4_request, "
            "SignedHeaders=host, Signature=deadbeef"
        ),
    }
    flow = _make_flow(
        host=f"{service}.eu-north-1.amazonaws.com",
        method="POST",
        path="/",
        headers=req_headers,
        content=content,
    )
    gw.request(flow)
    assert flow.response is not None
    assert flow.response.status_code == 403


def test_aws_resigns_valid_read_request(tmp_path: Path) -> None:
    gw = _make_gateway(
        tmp_path,
        aws_creds={
            "default": {
                "AccessKeyId": "AKIAFAKEKEY123456789",
                "SecretAccessKey": "super-secret",
                "SessionToken": "session-tok",
            }
        },
    )
    flow = _make_flow(
        host="ec2.eu-north-1.amazonaws.com",
        method="POST",
        path="/",
        headers={
            "content-type": "application/x-www-form-urlencoded",
            "authorization": (
                "AWS4-HMAC-SHA256 Credential=profile:default/20260101/eu-north-1/ec2/aws4_request, "
                "SignedHeaders=host, Signature=deadbeef"
            ),
        },
        content=b"Action=DescribeInstances&Version=2016-11-15",
    )
    gw.request(flow)
    assert flow.response is None
    assert "AKIAFAKEKEY123456789" in flow.request.headers["Authorization"]
    assert flow.request.headers["X-Amz-Security-Token"] == "session-tok"


def test_github_graphql_allows_read_and_blocks_mutations(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("GH_TOKEN", "real-gh-token")
    gw = _make_gateway(tmp_path)

    read_flow = _make_flow(
        host="api.github.com",
        method="POST",
        path="/graphql",
        content=json.dumps({"query": "query { viewer { login } }"}).encode(),
    )
    gw.request(read_flow)
    assert read_flow.response is None
    assert read_flow.request.headers["authorization"] == "Bearer real-gh-token"

    for bad_body in (
        json.dumps({"query": "mutation { deleteBranch(input: {}) { clientMutationId } }"}).encode(),
        json.dumps({"query": "# harmless comment\nmutation { closeIssue(input: {}) { id } }"}).encode(),
        b"not-json",
        b"{}",
    ):
        bad_flow = _make_flow(
            host="api.github.com",
            method="POST",
            path="/graphql",
            content=bad_body,
        )
        gw.request(bad_flow)
        assert bad_flow.response is not None
        assert bad_flow.response.status_code == 403


def test_malformed_routes_json_fails_closed_and_logs_stderr(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    gw = _make_gateway(tmp_path, egress_mode="strict")
    (tmp_path / "routes.override.json").write_text("{invalid json", encoding="utf-8")

    flow = _make_flow(host="ai-gateway.sellpy.net", method="POST", path="/mcp")
    gw.request(flow)
    assert flow.response is not None
    assert flow.response.status_code == 403
    assert "Failed to load" in capsys.readouterr().err


def test_sse_response_is_streamed(tmp_path: Path) -> None:
    gateway = _make_gateway(tmp_path)
    flow = _make_flow(host="api.anthropic.com", method="POST", path="/v1/messages")
    headers = http.Headers([(b"content-type", b"text/event-stream; charset=utf-8")])
    flow.response = SimpleNamespace(headers=headers, stream=False)

    gateway.responseheaders(flow)

    assert flow.response.stream is True


def test_sse_hook_leaves_denial_buffered(tmp_path: Path) -> None:
    gateway = _make_gateway(tmp_path)
    flow = _make_flow(host="unlisted.example", method="POST")
    gateway.request(flow)

    gateway.responseheaders(flow)

    assert flow.response.status_code == 403
    assert not flow.response.stream
