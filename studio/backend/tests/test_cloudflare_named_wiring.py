# SPDX-License-Identifier: AGPL-3.0-only
# Copyright 2026-present the Unsloth AI Inc. team. All rights reserved. See /studio/LICENSE.AGPL-3.0

"""Named-tunnel wiring for cloudflare_tunnel.py; loads the module without the venv, like test_cloudflare_tunnel.py."""

import importlib.util
import io
import types
from pathlib import Path

import pytest

_BACKEND = Path(__file__).resolve().parent.parent
_CT_PY = _BACKEND / "cloudflare_tunnel.py"


def _load_ct():
    spec = importlib.util.spec_from_file_location("cloudflare_tunnel", _CT_PY)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


ct = _load_ct()


def _fake_proc(text):
    return types.SimpleNamespace(stdout = io.StringIO(text))


_NAMED_TOKEN = "dummy-token-for-tests-only"
_NAMED_URL = "https://studio.example.com"


def _named_config(token=_NAMED_TOKEN):
    from cloudflare_named_tunnel import NamedTunnelConfig

    return NamedTunnelConfig(token=token, public_url=_NAMED_URL, source="env")


class _NamedStubTunnel:
    instances = []

    def __init__(self, port, binary, protocol = None, origin_host = "localhost"):
        self.port = port
        self.binary = binary
        self.protocol = protocol
        self.origin_host = origin_host
        self.url = None
        self.named_config = None
        type(self).instances.append(self)

    def start(self):
        if self.named_config is not None:
            self.url = self.named_config.public_url

    def wait_for_ready(self, timeout):
        return self.url

    def stop(self):
        pass

    def output_tail(self):
        return "stub tail"


def _named_request(**overrides):
    values = {"port": 8888, "named_config": _named_config(), "managed_by": "colab"}
    values.update(overrides)
    return ct.StartStudioTunnelRequest(**values)


def test_named_config_defaults_none_and_constructor_unchanged():
    import inspect

    params = list(inspect.signature(ct.CloudflareTunnel.__init__).parameters)
    assert params == ["self", "port", "binary", "protocol", "origin_host"]
    assert ct.CloudflareTunnel(8888, "/bin/cloudflared").named_config is None


def test_start_studio_tunnel_signature_unchanged():
    import inspect

    params = list(inspect.signature(ct.start_studio_tunnel).parameters)
    assert params == ["port", "timeout", "managed_by", "admission", "origin_host"]


class _CaptureProc:
    pid = 424243
    stdout = io.StringIO("")

    def poll(self):
        return 0

    def terminate(self):
        pass

    def wait(self, timeout = None):
        return 0

    def kill(self):
        pass


def _capture_popen(monkeypatch):
    captured = {}

    def fake_popen(*args, **kwargs):
        captured["args"] = args
        captured["kwargs"] = kwargs
        return _CaptureProc()

    monkeypatch.setattr(ct.subprocess, "Popen", fake_popen)
    return captured


def test_named_start_token_only_in_child_env(monkeypatch):
    captured = _capture_popen(monkeypatch)
    tunnel = ct.CloudflareTunnel(8888, "/bin/cloudflared")
    tunnel.named_config = _named_config()
    try:
        tunnel.start()
        argv = captured["args"][0]
        assert argv == ["/bin/cloudflared", "tunnel", "run", "--no-autoupdate"]
        assert all(_NAMED_TOKEN not in part for part in argv)
        assert captured["kwargs"].get("env", {})["TUNNEL_TOKEN"] == _NAMED_TOKEN
        assert not captured["kwargs"].get("shell")
    finally:
        tunnel.stop()


def test_quick_start_argv_unchanged_when_named_config_none(monkeypatch):
    monkeypatch.setenv("TUNNEL_TOKEN", _NAMED_TOKEN)
    monkeypatch.setenv("CF_TUNNEL_TOKEN", _NAMED_TOKEN)
    monkeypatch.setenv("DUMMY_SENTINEL", "present")
    captured = _capture_popen(monkeypatch)
    tunnel = ct.CloudflareTunnel(8888, "/bin/cloudflared")
    try:
        tunnel.start()
        argv = captured["args"][0]
        expected = ["/bin/cloudflared", "tunnel", "--url", ct._origin_url("localhost", 8888)]
        assert argv == expected + ["--no-autoupdate"]
        assert _NAMED_TOKEN not in str(captured["args"])
        env = captured["kwargs"].get("env") or {}
        assert _NAMED_TOKEN not in str(env)
        assert "TUNNEL_TOKEN" not in env
        assert "CF_TUNNEL_TOKEN" not in env
        assert env.get("DUMMY_SENTINEL") == "present"
    finally:
        tunnel.stop()


def test_named_reader_preset_url_ready_only_after_registration():
    tunnel = ct.CloudflareTunnel(8888, "/bin/cloudflared")
    tunnel.named_config = _named_config()
    tunnel._reader(_fake_proc("INF connecting\n"))
    assert tunnel.url == _NAMED_URL
    assert tunnel.ready is False
    assert tunnel.wait_for_ready(0) is None
    assert "before the tunnel connection registered" in tunnel.error

    ready_tunnel = ct.CloudflareTunnel(8888, "/bin/cloudflared")
    ready_tunnel.named_config = _named_config()
    ready_tunnel._reader(_fake_proc("INF Registered tunnel connection connIndex=0\n"))
    assert ready_tunnel.url == _NAMED_URL
    assert ready_tunnel.ready is True
    assert ready_tunnel.wait_for_ready(0) == _NAMED_URL


def test_named_reader_redacts_token_from_tail():
    tunnel = ct.CloudflareTunnel(8888, "/bin/cloudflared")
    tunnel.named_config = _named_config()
    tunnel._reader(
        _fake_proc(f"ERR echo {_NAMED_TOKEN} mid-line\nINF Registered tunnel connection\n")
    )
    tail = tunnel.output_tail()
    assert _NAMED_TOKEN not in tail
    assert "***" in tail
    assert _NAMED_TOKEN not in (tunnel.error or "")
    assert _NAMED_TOKEN not in str(ct.get_studio_tunnel_status())


def test_start_named_publishes_only_after_verify_passes(monkeypatch):
    _NamedStubTunnel.instances = []
    events = []
    published = []

    def probe(url, **_kw):
        events.append("verify")
        return True

    def on_url(url):
        published.append(url)
        events.append(f"published:{url}")

    monkeypatch.setattr(ct, "ensure_cloudflared", lambda: "/bin/cloudflared")
    monkeypatch.setattr(ct, "CloudflareTunnel", _NamedStubTunnel)
    monkeypatch.setattr(ct, "verify_public_url", probe)
    ct.set_studio_tunnel_url_callback(on_url)
    try:
        assert ct.start_named_studio_tunnel(_named_request()) == _NAMED_URL
        assert events.index("verify") < events.index(f"published:{_NAMED_URL}")
        assert _NamedStubTunnel.instances[0].named_config.public_url == _NAMED_URL
        status = ct.get_studio_tunnel_status()
        assert status["state"] == "online"
        assert status["url"] == _NAMED_URL
        assert _NAMED_TOKEN not in str(status)
        assert published[-1] == _NAMED_URL
    finally:
        ct.stop_studio_tunnel()
        ct.set_studio_tunnel_url_callback(None)


def test_start_named_verify_failure_publishes_nothing(monkeypatch):
    _NamedStubTunnel.instances = []
    published = []
    monkeypatch.setattr(ct, "ensure_cloudflared", lambda: "/bin/cloudflared")
    monkeypatch.setattr(ct, "CloudflareTunnel", _NamedStubTunnel)
    monkeypatch.setattr(ct, "verify_public_url", lambda url, **_kw: False)
    ct.set_studio_tunnel_url_callback(published.append)
    try:
        assert ct.start_named_studio_tunnel(_named_request()) is None
        assert len(_NamedStubTunnel.instances) == 1
        assert _NAMED_URL not in published
        status = ct.get_studio_tunnel_status()
        assert status["state"] != "online"
        assert status["url"] is None
        assert _NAMED_TOKEN not in str(status)
    finally:
        ct.stop_studio_tunnel()
        ct.set_studio_tunnel_url_callback(None)


def test_start_named_without_config_fails_closed(monkeypatch):
    calls = []
    monkeypatch.setattr(ct, "ensure_cloudflared", lambda: calls.append(True) or "/bin/cloudflared")
    request = ct.StartStudioTunnelRequest(port=8888, managed_by="colab")
    assert ct.start_named_studio_tunnel(request) is None
    assert calls == []


def test_named_start_after_stop_leaves_no_phantom_url():
    tunnel = ct.CloudflareTunnel(8888, "/bin/cloudflared")
    tunnel.named_config = _named_config()
    tunnel.stop()
    tunnel.start()
    assert tunnel.url is None
    assert not tunnel._url_event.is_set()


def test_named_start_popen_failure_leaves_no_phantom_url(monkeypatch):
    def raising_popen(*_args, **_kwargs):
        raise OSError("spawn denied")

    monkeypatch.setattr(ct.subprocess, "Popen", raising_popen)
    tunnel = ct.CloudflareTunnel(8888, "/bin/cloudflared")
    tunnel.named_config = _named_config()
    with pytest.raises(OSError):
        tunnel.start()
    assert tunnel.url is None
    assert not tunnel._url_event.is_set()


def test_named_reader_keeps_preset_over_trycloudflare_line():
    tunnel = ct.CloudflareTunnel(8888, "/bin/cloudflared")
    tunnel.named_config = _named_config()
    tunnel._reader(_fake_proc("INF https://words.trycloudflare.com\nINF Registered tunnel connection\n"))
    assert tunnel.url == _NAMED_URL
    assert tunnel.wait_for_ready(0) == _NAMED_URL


def test_named_output_tail_redacts_token_at_join_time():
    tunnel = ct.CloudflareTunnel(8888, "/bin/cloudflared")
    tunnel.named_config = _named_config()
    tunnel._tail.append(f"leaked {_NAMED_TOKEN} here")
    tail = tunnel.output_tail()
    assert _NAMED_TOKEN not in tail
    assert "***" in tail


def test_named_start_http2_protocol_in_argv_token_in_env(monkeypatch):
    captured = _capture_popen(monkeypatch)
    tunnel = ct.CloudflareTunnel(8888, "/bin/cloudflared", protocol="http2")
    tunnel.named_config = _named_config()
    try:
        tunnel.start()
        argv = captured["args"][0]
        assert argv == ["/bin/cloudflared", "tunnel", "run", "--no-autoupdate", "--protocol", "http2"]
        assert captured["kwargs"]["env"]["TUNNEL_TOKEN"] == _NAMED_TOKEN
        assert all(_NAMED_TOKEN not in part for part in argv)
    finally:
        tunnel.stop()


def _stage_online(monkeypatch, active_config, active_url):
    confirmed = []
    monkeypatch.setattr(ct, "ensure_cloudflared", lambda: confirmed.append(True) or "/bin/cloudflared")
    monkeypatch.setattr(ct, "CloudflareTunnel", _NamedStubTunnel)
    monkeypatch.setattr(ct, "verify_public_url", lambda url, **_kw: True)
    active = _NamedStubTunnel(8888, "/bin/cloudflared")
    active.named_config = active_config
    active.url = active_url
    _NamedStubTunnel.instances = []
    ct._active_tunnel = active
    ct._tunnel_state = "online"
    ct._tunnel_owner = "colab"
    ct._tunnel_port = 8888
    ct._tunnel_url = active_url
    return confirmed


def test_quick_request_reuses_named_active(monkeypatch):
    confirmed = _stage_online(monkeypatch, _named_config(), _NAMED_URL)
    try:
        assert ct.start_studio_tunnel(8888, managed_by="colab") == _NAMED_URL
        assert confirmed == []
        assert _NamedStubTunnel.instances == []
    finally:
        ct.stop_studio_tunnel()


def test_named_request_replaces_quick_active(monkeypatch):
    _stage_online(monkeypatch, None, "https://quick.example.com")
    try:
        assert ct.start_named_studio_tunnel(_named_request()) == _NAMED_URL
        assert len(_NamedStubTunnel.instances) == 1
    finally:
        ct.stop_studio_tunnel()


def test_named_same_url_rotated_token_reuses_online(monkeypatch):
    confirmed = _stage_online(monkeypatch, _named_config(), _NAMED_URL)
    rotated = _named_config(token="dummy-rotated-token")
    try:
        assert ct.start_named_studio_tunnel(_named_request(named_config=rotated)) == _NAMED_URL
        assert confirmed == []
        assert _NamedStubTunnel.instances == []
    finally:
        ct.stop_studio_tunnel()


def test_named_different_url_replaces_online(monkeypatch):
    _stage_online(monkeypatch, _named_config(), _NAMED_URL)
    from cloudflare_named_tunnel import NamedTunnelConfig

    other = NamedTunnelConfig(token=_NAMED_TOKEN, public_url="https://other.example.com")
    try:
        assert ct.start_named_studio_tunnel(_named_request(named_config=other)) == "https://other.example.com"
        assert len(_NamedStubTunnel.instances) == 1
        assert ct._active_tunnel.named_config.public_url == "https://other.example.com"
    finally:
        ct.stop_studio_tunnel()
