# SPDX-License-Identifier: AGPL-3.0-only
# Copyright 2026-present the Unsloth AI Inc. team. All rights reserved. See /studio/LICENSE.AGPL-3.0

"""Named-tunnel core contract. Dummy values only; never the real repo-root .cloudflared file."""

import dataclasses
import os
from pathlib import Path

import pytest

from cloudflare_named_tunnel import (
    DEFAULT_ORIGIN_PORT,
    NamedTunnelConfig,
    NamedTunnelConfigError,
    build_named_spawn,
    default_cloudflared_path,
    domain_from_hostname_or_url,
    materialize_cloudflared_file,
    parse_cloudflared_file,
    redact_secret,
    resolve_named_tunnel_config,
)

TOKEN = "dummy-token-for-tests-only"
PUBLIC_URL = "https://studio.example.com"
TUNNEL_ID = "00000000-0000-4000-8000-000000000000"
DOMAIN = "example.com"


def _cfg(**overrides):
    values = {"token": TOKEN, "public_url": PUBLIC_URL}
    values.update(overrides)
    return NamedTunnelConfig(**values)


def _write(tmp_path, text, name=".cloudflared"):
    path = tmp_path / name
    path.write_text(text, encoding="utf-8")
    return path


def test_dto_defaults():
    cfg = _cfg()
    assert cfg.tunnel_id == ""
    assert cfg.origin_port == DEFAULT_ORIGIN_PORT == 8888
    assert cfg.source == ""


def test_dto_repr_and_str_redact_token():
    cfg = _cfg(tunnel_id=TUNNEL_ID, source="env")
    assert TOKEN not in repr(cfg)
    assert TOKEN not in str(cfg)
    assert "***" in repr(cfg)
    assert "***" in str(cfg)


def test_dto_normalizes_public_url():
    assert _cfg(public_url="HTTPS://STUDIO.EXAMPLE.COM/").public_url == PUBLIC_URL


def test_dto_is_frozen():
    with pytest.raises(dataclasses.FrozenInstanceError):
        _cfg().token = "changed"


@pytest.mark.parametrize("token", ["", "   ", "tok en", "tok\ntoken", f"\t{TOKEN}"])
def test_dto_rejects_bad_token(token):
    with pytest.raises(NamedTunnelConfigError) as excinfo:
        _cfg(token=token)
    assert token not in str(excinfo.value) or token == ""


@pytest.mark.parametrize(
    "url",
    [
        "http://studio.example.com",
        "studio.example.com",
        "https://user:pass@studio.example.com",
        "https://studio.example.com?x=1",
        "https://studio.example.com#frag",
        "https:///path",
        "https://studio.example.com/api/health",
        "https://studio.example.com:0",
        "https://studio.example.com:99999",
        "https://[bad",
        'https://exa"mple.com',
        "https://exa'mple.com",
        "https://<script>.com",
        "https://exa<mple.com",
        "https://exa_mple.com",
        "https://a..b.com",
    ],
)
def test_dto_rejects_bad_public_url(url):
    with pytest.raises(NamedTunnelConfigError) as excinfo:
        _cfg(public_url=url)
    assert "pass" not in str(excinfo.value)


@pytest.mark.parametrize("port", [0, -1, 65536, "8888", True, 88.5])
def test_dto_rejects_bad_origin_port(port):
    with pytest.raises(NamedTunnelConfigError):
        _cfg(origin_port=port)


def test_parse_missing_file_returns_none(tmp_path):
    assert parse_cloudflared_file(tmp_path / "absent") is None


def test_parse_tunnel_id_and_domain_derives_url(tmp_path):
    path = _write(tmp_path, f"Tunnel_ID={TUNNEL_ID}\nDomain={DOMAIN}\n")
    parsed = parse_cloudflared_file(path)
    assert parsed.tunnel_id == TUNNEL_ID
    assert parsed.domain == DOMAIN
    assert parsed.public_url == PUBLIC_URL
    assert parsed.origin_port == DEFAULT_ORIGIN_PORT


def test_parse_hostname_bare_host_overrides_domain(tmp_path):
    path = _write(tmp_path, f"Domain={DOMAIN}\nHostname=custom.example.com\n")
    assert parse_cloudflared_file(path).public_url == "https://custom.example.com"


def test_parse_url_overrides_hostname_and_normalizes(tmp_path):
    text = "Hostname=custom.example.com\nURL=https://other.example.com/\n"
    assert parse_cloudflared_file(_write(tmp_path, text)).public_url == "https://other.example.com"


def test_parse_trims_whitespace_crlf_and_ignores_comments(tmp_path):
    text = f"  Tunnel_ID = {TUNNEL_ID} \r\n\n# a comment\r\n Domain = {DOMAIN} \r\n"
    parsed = parse_cloudflared_file(_write(tmp_path, text))
    assert parsed.tunnel_id == TUNNEL_ID
    assert parsed.public_url == PUBLIC_URL


def test_parse_port(tmp_path):
    path = _write(tmp_path, f"Domain={DOMAIN}\nPort=9001\n")
    assert parse_cloudflared_file(path).origin_port == 9001


@pytest.mark.parametrize("port", ["abc", "0", "70000", "88.5"])
def test_parse_malformed_port_raises(tmp_path, port):
    path = _write(tmp_path, f"Domain={DOMAIN}\nPort={port}\n")
    with pytest.raises(NamedTunnelConfigError):
        parse_cloudflared_file(path)


def test_parse_rejects_non_https_explicit_url(tmp_path):
    path = _write(tmp_path, "URL=http://studio.example.com\n")
    with pytest.raises(NamedTunnelConfigError):
        parse_cloudflared_file(path)


def test_parse_empty_file_is_present_but_empty(tmp_path):
    parsed = parse_cloudflared_file(_write(tmp_path, ""))
    assert parsed is not None
    assert parsed.tunnel_id == ""
    assert parsed.domain == ""
    assert parsed.public_url is None


def test_parse_ignores_lines_without_equals(tmp_path):
    path = _write(tmp_path, f"garbage line\nTunnel_ID={TUNNEL_ID}\n")
    assert parse_cloudflared_file(path).tunnel_id == TUNNEL_ID


@pytest.mark.parametrize(
    "value,expected",
    [
        ("https://studio.example.com/", DOMAIN),
        ("studio.example.com", DOMAIN),
        ("https://example.com/path?q=1", DOMAIN),
        ("EXAMPLE.COM", DOMAIN),
        ("https://studio.example.com:8443/", DOMAIN),
        ("example.com", DOMAIN),
        ("", ""),
        ("   ", ""),
        ("https://[bad", ""),
    ],
)
def test_domain_from_hostname_or_url(value, expected):
    assert domain_from_hostname_or_url(value) == expected


def test_redact_secret_replaces_all_occurrences():
    text = f"a {TOKEN} b {TOKEN} c"
    assert redact_secret(text, TOKEN) == "a *** b *** c"


def test_redact_secret_noop_cases():
    assert redact_secret("plain", TOKEN) == "plain"
    assert redact_secret("plain", "") == "plain"
    assert redact_secret("", TOKEN) == ""


def test_build_named_spawn_argv_and_env(monkeypatch):
    monkeypatch.setenv("DUMMY_SENTINEL", "present")
    monkeypatch.setenv("TUNNEL_TOKEN", "ambient-dummy")
    monkeypatch.setenv("CF_TUNNEL_TOKEN", "dummy-cf-token")
    argv, env = build_named_spawn("/bin/cloudflared", _cfg())
    assert argv == ["/bin/cloudflared", "tunnel", "run", "--no-autoupdate"]
    assert all(TOKEN not in part for part in argv)
    assert env["TUNNEL_TOKEN"] == TOKEN
    assert "CF_TUNNEL_TOKEN" not in env
    assert os.environ["CF_TUNNEL_TOKEN"] == "dummy-cf-token"
    assert env["DUMMY_SENTINEL"] == "present"
    env["TUNNEL_TOKEN"] = "mutated"
    env["DUMMY_SENTINEL"] = "mutated"
    assert os.environ.get("TUNNEL_TOKEN") == "ambient-dummy"
    assert os.environ.get("DUMMY_SENTINEL") == "present"


def test_build_named_spawn_protocol_retry():
    argv, env = build_named_spawn("/bin/cloudflared", _cfg(), "http2")
    assert argv == ["/bin/cloudflared", "tunnel", "run", "--no-autoupdate", "--protocol", "http2"]
    assert all(TOKEN not in part for part in argv)
    assert env["TUNNEL_TOKEN"] == TOKEN


def test_materialize_writes_only_id_and_domain(tmp_path):
    path = tmp_path / ".cloudflared"
    assert materialize_cloudflared_file(path, TUNNEL_ID, DOMAIN) is True
    content = path.read_text(encoding="utf-8")
    assert content == f"Tunnel_ID={TUNNEL_ID}\nDomain={DOMAIN}\n"
    assert TOKEN not in content
    assert parse_cloudflared_file(path).public_url == PUBLIC_URL


def test_materialize_never_overwrites(tmp_path):
    path = _write(tmp_path, "sentinel=keep\n")
    assert materialize_cloudflared_file(path, TUNNEL_ID, DOMAIN) is False
    assert path.read_text(encoding="utf-8") == "sentinel=keep\n"


@pytest.mark.parametrize("tunnel_id,domain", [("", DOMAIN), (TUNNEL_ID, ""), ("  ", "  ")])
def test_materialize_requires_both_values(tmp_path, tunnel_id, domain):
    path = tmp_path / ".cloudflared"
    assert materialize_cloudflared_file(path, tunnel_id, domain) is False
    assert not path.exists()


def test_materialize_normalizes_studio_url_domain(tmp_path):
    path = tmp_path / ".cloudflared"
    assert materialize_cloudflared_file(path, TUNNEL_ID, "https://studio.example.com/") is True
    assert path.read_text(encoding="utf-8") == f"Tunnel_ID={TUNNEL_ID}\nDomain={DOMAIN}\n"


def test_default_cloudflared_path_is_repo_root_file():
    path = default_cloudflared_path()
    assert isinstance(path, Path)
    assert path.name == ".cloudflared"
    assert path.parent == Path(__file__).resolve().parents[3]


def test_resolve_no_intent_returns_none(tmp_path):
    assert resolve_named_tunnel_config(env={}, cloudflared_path=tmp_path / "absent") is None


def test_resolve_explicit_wins(tmp_path):
    explicit = _cfg(public_url="https://explicit.example.com")
    env = {"CF_TUNNEL_TOKEN": "dummy-env-token", "CF_TUNNEL_URL": "https://env.example.com"}
    path = _write(tmp_path, f"Tunnel_ID={TUNNEL_ID}\nDomain={DOMAIN}\n")
    resolved = resolve_named_tunnel_config(explicit, env=env, cloudflared_path=path)
    assert resolved.public_url == "https://explicit.example.com"
    assert resolved.token == TOKEN
    assert resolved.source == "explicit"


def test_resolve_env_only(tmp_path):
    env = {"CF_TUNNEL_TOKEN": TOKEN, "CF_TUNNEL_URL": PUBLIC_URL}
    resolved = resolve_named_tunnel_config(env=env, cloudflared_path=tmp_path / "absent")
    assert resolved.public_url == PUBLIC_URL
    assert resolved.token == TOKEN
    assert resolved.tunnel_id == ""
    assert resolved.origin_port == DEFAULT_ORIGIN_PORT
    assert resolved.source == "env"


def test_resolve_env_precedence_primary_keys(tmp_path):
    env = {
        "CF_TUNNEL_TOKEN": TOKEN,
        "TUNNEL_TOKEN": "dummy-fallback-token",
        "CF_TUNNEL_URL": PUBLIC_URL,
        "CF_TUNNEL_HOSTNAME": "https://other.example.com",
    }
    resolved = resolve_named_tunnel_config(env=env, cloudflared_path=tmp_path / "absent")
    assert resolved.token == TOKEN
    assert resolved.public_url == PUBLIC_URL


def test_resolve_fallback_token_and_bare_hostname(tmp_path):
    env = {"TUNNEL_TOKEN": TOKEN, "CF_TUNNEL_HOSTNAME": "studio.example.com"}
    resolved = resolve_named_tunnel_config(env=env, cloudflared_path=tmp_path / "absent")
    assert resolved.token == TOKEN
    assert resolved.public_url == PUBLIC_URL
    assert resolved.source == "env"


def test_resolve_env_token_with_file_url(tmp_path):
    path = _write(tmp_path, f"Tunnel_ID={TUNNEL_ID}\nDomain={DOMAIN}\nPort=9001\n")
    resolved = resolve_named_tunnel_config(env={"CF_TUNNEL_TOKEN": TOKEN}, cloudflared_path=path)
    assert resolved.public_url == PUBLIC_URL
    assert resolved.tunnel_id == TUNNEL_ID
    assert resolved.origin_port == 9001
    assert resolved.source == "file"


def test_resolve_env_url_wins_file_enriches_id_and_port(tmp_path):
    path = _write(tmp_path, f"Tunnel_ID={TUNNEL_ID}\nDomain={DOMAIN}\nPort=9002\n")
    env = {"CF_TUNNEL_TOKEN": TOKEN, "CF_TUNNEL_URL": "https://env.example.com"}
    resolved = resolve_named_tunnel_config(env=env, cloudflared_path=path)
    assert resolved.public_url == "https://env.example.com"
    assert resolved.tunnel_id == TUNNEL_ID
    assert resolved.origin_port == 9002
    assert resolved.source == "env"


def test_resolve_token_only_raises_naming_url_side(tmp_path):
    with pytest.raises(NamedTunnelConfigError) as excinfo:
        resolve_named_tunnel_config(env={"CF_TUNNEL_TOKEN": TOKEN}, cloudflared_path=tmp_path / "absent")
    message = str(excinfo.value)
    assert "CF_TUNNEL_URL" in message
    assert "CF_DOMAIN" in message
    assert ".cloudflared" in message
    assert TOKEN not in message


def test_resolve_env_url_only_raises_naming_token(tmp_path):
    with pytest.raises(NamedTunnelConfigError) as excinfo:
        resolve_named_tunnel_config(env={"CF_TUNNEL_URL": PUBLIC_URL}, cloudflared_path=tmp_path / "absent")
    message = str(excinfo.value)
    assert "CF_TUNNEL_TOKEN" in message
    assert PUBLIC_URL not in message


@pytest.mark.parametrize(
    "text",
    ["", f"Tunnel_ID={TUNNEL_ID}\n", f"Domain={DOMAIN}\n"],
)
def test_resolve_file_only_raises_naming_token(tmp_path, text):
    path = _write(tmp_path, text)
    with pytest.raises(NamedTunnelConfigError) as excinfo:
        resolve_named_tunnel_config(env={}, cloudflared_path=path)
    assert "CF_TUNNEL_TOKEN" in str(excinfo.value)


@pytest.mark.parametrize("text", ["", f"Tunnel_ID={TUNNEL_ID}\n"])
def test_resolve_token_with_file_without_url_raises(tmp_path, text):
    path = _write(tmp_path, text)
    with pytest.raises(NamedTunnelConfigError) as excinfo:
        resolve_named_tunnel_config(env={"CF_TUNNEL_TOKEN": TOKEN}, cloudflared_path=path)
    message = str(excinfo.value)
    assert "CF_TUNNEL_URL" in message
    assert TOKEN not in message


def test_resolve_invalid_env_token_is_token_free(tmp_path):
    env = {"CF_TUNNEL_TOKEN": "dummy token value", "CF_TUNNEL_URL": PUBLIC_URL}
    with pytest.raises(NamedTunnelConfigError) as excinfo:
        resolve_named_tunnel_config(env=env, cloudflared_path=tmp_path / "absent")
    assert "dummy token value" not in str(excinfo.value)


def test_resolve_invalid_env_url_is_token_free(tmp_path):
    env = {"CF_TUNNEL_TOKEN": TOKEN, "CF_TUNNEL_URL": "http://studio.example.com"}
    with pytest.raises(NamedTunnelConfigError) as excinfo:
        resolve_named_tunnel_config(env=env, cloudflared_path=tmp_path / "absent")
    assert TOKEN not in str(excinfo.value)


def test_resolve_malformed_file_port_raises_when_file_needed(tmp_path):
    path = _write(tmp_path, f"Domain={DOMAIN}\nPort=abc\n")
    with pytest.raises(NamedTunnelConfigError):
        resolve_named_tunnel_config(env={"CF_TUNNEL_TOKEN": TOKEN}, cloudflared_path=path)


def test_resolve_env_complete_ignores_malformed_file_port(tmp_path):
    path = _write(tmp_path, f"Domain={DOMAIN}\nPort=abc\n")
    env = {"CF_TUNNEL_TOKEN": TOKEN, "CF_TUNNEL_URL": PUBLIC_URL}
    resolved = resolve_named_tunnel_config(env=env, cloudflared_path=path)
    assert resolved.public_url == PUBLIC_URL
    assert resolved.origin_port == DEFAULT_ORIGIN_PORT
    assert resolved.tunnel_id == ""
    assert resolved.source == "env"


def test_resolve_malformed_env_url_raises_token_free(tmp_path):
    env = {"CF_TUNNEL_TOKEN": TOKEN, "CF_TUNNEL_URL": "https://[bad"}
    with pytest.raises(NamedTunnelConfigError) as excinfo:
        resolve_named_tunnel_config(env=env, cloudflared_path=tmp_path / "absent")
    assert TOKEN not in str(excinfo.value)


def test_resolve_env_complete_ignores_bad_file_domain(tmp_path):
    path = _write(tmp_path, f"Tunnel_ID={TUNNEL_ID}\nDomain=https://[bad\n")
    env = {"CF_TUNNEL_TOKEN": TOKEN, "CF_TUNNEL_URL": PUBLIC_URL}
    resolved = resolve_named_tunnel_config(env=env, cloudflared_path=path)
    assert resolved.public_url == PUBLIC_URL
    assert resolved.tunnel_id == TUNNEL_ID
    assert resolved.origin_port == DEFAULT_ORIGIN_PORT
    assert resolved.source == "env"


def test_resolve_rejects_non_config_explicit(tmp_path):
    with pytest.raises(NamedTunnelConfigError):
        resolve_named_tunnel_config("not-a-config", env={}, cloudflared_path=tmp_path / "absent")
