# SPDX-License-Identifier: AGPL-3.0-only
# Copyright 2026-present the Unsloth AI Inc. team. All rights reserved. See /studio/LICENSE.AGPL-3.0

"""Simulated Colab Run-All for named tunnels: real core, fake binary/Popen/verify. Dummies only."""

import importlib.util
import json
import os
import re
import sys
import threading
import types
from pathlib import Path

import cloudflare_named_tunnel as named_mod
import colab

TOKEN = "dummy-token-for-tests-only"
URL = "https://studio.example.com"
QUICK_URL = "https://words.trycloudflare.com"
TUNNEL_ID = "00000000-0000-4000-8000-000000000000"
DOMAIN = "example.com"
BINARY = "/bin/cloudflared"
EXPECTED_PORT = 8888
AUTO_PORT = 8889
REGISTERED_LINE = "INF Registered tunnel connection connIndex=0\n"
QUICK_LINES = ["INF https://words.trycloudflare.com\n", REGISTERED_LINE]

_BACKEND = Path(__file__).resolve().parent.parent
_CT_PY = _BACKEND / "cloudflare_tunnel.py"


def _load_ct():
    spec = importlib.util.spec_from_file_location("cloudflare_tunnel", _CT_PY)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


ct = _load_ct()


class _BlockingStdout:
    def __init__(self, proc, lines):
        self._proc = proc
        self._lines = list(lines)

    def __iter__(self):
        return self

    def __next__(self):
        if self._lines:
            return self._lines.pop(0)
        self._proc.done.wait()
        raise StopIteration


class _FakeProc:
    pid = 424242

    def __init__(self, lines):
        self.done = threading.Event()
        self.stdout = _BlockingStdout(self, lines)

    def poll(self):
        return None if not self.done.is_set() else 0

    def terminate(self):
        self.done.set()

    def kill(self):
        self.done.set()

    def wait(self, timeout=None):
        self.done.set()
        return 0


def _clear_named_env(monkeypatch):
    names = (
        "CF_TUNNEL_TOKEN", "TUNNEL_TOKEN", "CF_TUNNEL_URL",
        "CF_TUNNEL_HOSTNAME", "CF_TUNNEL_ID", "CF_DOMAIN",
    )
    for name in names:
        monkeypatch.delenv(name, raising=False)


def _stage_tmp(monkeypatch, tmp_path):
    path = tmp_path / ".cloudflared"
    monkeypatch.setattr(named_mod, "default_cloudflared_path", lambda: path)
    _clear_named_env(monkeypatch)
    monkeypatch.setattr(colab, "_bootstrap_password_pending", lambda: False)
    return path


def _stage_real(monkeypatch, tmp_path, lines):
    path = _stage_tmp(monkeypatch, tmp_path)
    monkeypatch.setitem(sys.modules, "cloudflare_tunnel", ct)
    events, spawns = [], []

    def fake_popen(*args, **kwargs):
        spawns.append((args, kwargs))
        return _FakeProc(lines)

    def fake_verify(url, **_kw):
        events.append(("verify", url))
        return True

    def publish(url):
        events.append(("publish", url))

    monkeypatch.setattr(ct.subprocess, "Popen", fake_popen)
    monkeypatch.setattr(ct, "ensure_cloudflared", lambda: BINARY)
    monkeypatch.setattr(ct, "verify_public_url", fake_verify)
    monkeypatch.setattr(colab, "_publish_cloudflare_url", publish)
    return types.SimpleNamespace(path=path, spawns=spawns, events=events)


def _teardown_real():
    ct.stop_studio_tunnel()
    ct.set_studio_tunnel_url_callback(None)


def _capture_warnings(monkeypatch):
    warnings = []
    monkeypatch.setattr(colab.logger, "warning", lambda msg, **_kw: warnings.append(str(msg)))
    return warnings


def _published_presets(staged):
    return [url for kind, url in staged.events if kind == "publish" and url]


def _assert_single_named_spawn(staged):
    assert len(staged.spawns) == 1
    argv = staged.spawns[0][0][0]
    env = staged.spawns[0][1].get("env") or {}
    assert argv == [BINARY, "tunnel", "run", "--no-autoupdate"]
    assert all(TOKEN not in part for part in argv)
    assert env.get("TUNNEL_TOKEN") == TOKEN
    assert "CF_TUNNEL_TOKEN" not in env
    assert not staged.spawns[0][1].get("shell")
    assert [event for event in staged.events if event[0] == "verify"] == [("verify", URL)]
    assert staged.events.index(("verify", URL)) < staged.events.index(("publish", URL))
    assert _published_presets(staged) == [URL]
    status = ct.get_studio_tunnel_status()
    assert status["url"] == URL
    assert status["state"] == "online"
    assert TOKEN not in str(status)


def _assert_no_spawn_or_publish(staged):
    assert staged.spawns == []
    assert _published_presets(staged) == []
    assert [event for event in staged.events if event[0] == "verify"] == []
    assert ct.get_studio_tunnel_status()["url"] is None


def test_runall_file_path_materializes_then_single_named_spawn(monkeypatch, tmp_path):
    staged = _stage_real(monkeypatch, tmp_path, [REGISTERED_LINE])
    assert not staged.path.exists()
    monkeypatch.setenv("CF_TUNNEL_TOKEN", TOKEN)
    monkeypatch.setenv("CF_TUNNEL_ID", TUNNEL_ID)
    monkeypatch.setenv("CF_DOMAIN", DOMAIN)
    env_url = os.environ.get("CF_TUNNEL_URL", "")
    domain = os.environ.get("CF_DOMAIN") or named_mod.domain_from_hostname_or_url(env_url)
    written = named_mod.materialize_cloudflared_file(
        named_mod.default_cloudflared_path(), os.environ.get("CF_TUNNEL_ID", ""), domain
    )
    assert written is True
    content = staged.path.read_text(encoding="utf-8")
    assert content == f"Tunnel_ID={TUNNEL_ID}\nDomain={DOMAIN}\n"
    assert TOKEN not in content
    try:
        assert colab.start_cloudflare_tunnel(EXPECTED_PORT) == URL
        _assert_single_named_spawn(staged)
    finally:
        _teardown_real()


def test_runall_env_only_single_named_spawn(monkeypatch, tmp_path):
    staged = _stage_real(monkeypatch, tmp_path, [REGISTERED_LINE])
    assert not staged.path.exists()
    monkeypatch.setenv("CF_TUNNEL_TOKEN", TOKEN)
    monkeypatch.setenv("CF_TUNNEL_URL", URL)
    try:
        assert colab.start_cloudflare_tunnel(EXPECTED_PORT) == URL
        _assert_single_named_spawn(staged)
        assert not staged.path.exists()
    finally:
        _teardown_real()


def test_file_present_missing_token_fail_closed(monkeypatch, tmp_path):
    staged = _stage_real(monkeypatch, tmp_path, [REGISTERED_LINE])
    staged.path.write_text(f"Tunnel_ID={TUNNEL_ID}\nDomain={DOMAIN}\n", encoding="utf-8")
    warnings = _capture_warnings(monkeypatch)
    try:
        assert colab.start_cloudflare_tunnel(EXPECTED_PORT) is None
        _assert_no_spawn_or_publish(staged)
        assert any("CF_TUNNEL_TOKEN" in message for message in warnings)
    finally:
        _teardown_real()


def test_token_only_names_missing_url_side(monkeypatch, tmp_path):
    staged = _stage_real(monkeypatch, tmp_path, [REGISTERED_LINE])
    warnings = _capture_warnings(monkeypatch)
    monkeypatch.setenv("CF_TUNNEL_TOKEN", TOKEN)
    try:
        assert colab.start_cloudflare_tunnel(EXPECTED_PORT) is None
        _assert_no_spawn_or_publish(staged)
        joined = "\n".join(warnings)
        assert "CF_TUNNEL_URL" in joined
        assert "CF_DOMAIN" in joined
        assert TOKEN not in joined
    finally:
        _teardown_real()


def test_port_mismatch_8889_refused(monkeypatch, tmp_path):
    staged = _stage_real(monkeypatch, tmp_path, [REGISTERED_LINE])
    warnings = _capture_warnings(monkeypatch)
    monkeypatch.setenv("CF_TUNNEL_TOKEN", TOKEN)
    monkeypatch.setenv("CF_TUNNEL_URL", URL)
    try:
        assert colab.start_cloudflare_tunnel(AUTO_PORT) is None
        _assert_no_spawn_or_publish(staged)
        joined = "\n".join(warnings)
        assert str(EXPECTED_PORT) in joined
        assert str(AUTO_PORT) in joined
    finally:
        _teardown_real()


def test_port_mismatch_via_start_funnel_refused(monkeypatch, tmp_path):
    staged = _stage_real(monkeypatch, tmp_path, [REGISTERED_LINE])
    warnings = _capture_warnings(monkeypatch)
    monkeypatch.setenv("CF_TUNNEL_TOKEN", TOKEN)
    monkeypatch.setenv("CF_TUNNEL_URL", URL)
    shown = []
    monkeypatch.setattr(colab, "_is_studio_healthy", lambda port: True)
    monkeypatch.setattr(colab, "_finalize_colab_admin_password", lambda: None)
    monkeypatch.setattr(colab, "_show_and_embed", lambda port, **kw: shown.append((port, kw)))

    def interrupt(_seconds):
        raise KeyboardInterrupt

    monkeypatch.setattr("time.sleep", interrupt)
    try:
        colab.start(AUTO_PORT, cloudflare=True)
        _assert_no_spawn_or_publish(staged)
        assert shown[0][0] == AUTO_PORT
        assert shown[0][1]["cloudflare_url"] is None
        joined = "\n".join(warnings)
        assert str(EXPECTED_PORT) in joined
        assert str(AUTO_PORT) in joined
    finally:
        _teardown_real()


def test_bootstrap_pending_blocks_complete_named_config(monkeypatch, tmp_path):
    staged = _stage_real(monkeypatch, tmp_path, [REGISTERED_LINE])
    monkeypatch.setattr(colab, "_bootstrap_password_pending", lambda: True)
    warnings = _capture_warnings(monkeypatch)
    monkeypatch.setenv("CF_TUNNEL_TOKEN", TOKEN)
    monkeypatch.setenv("CF_TUNNEL_URL", URL)
    try:
        assert colab.start_cloudflare_tunnel(EXPECTED_PORT) is None
        _assert_no_spawn_or_publish(staged)
        assert any("bootstrap" in message for message in warnings)
    finally:
        _teardown_real()


def _notebook_path():
    candidates = [
        _BACKEND.parent / "Unsloth_Studio_Colab.ipynb",
        _BACKEND.parent.parent / "studio" / "Unsloth_Studio_Colab.ipynb",
    ]
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    raise AssertionError(f"notebook not found in {candidates}")


def _is_prepare_source(source):
    has_secrets_read = "userdata.get" in source and "CF_TUNNEL_TOKEN" in source
    has_env_write = re.search(r"os\.environ\[.*\]\s*=", source) is not None
    return has_secrets_read and has_env_write and "materialize_cloudflared_file" in source


def test_notebook_prepare_precedes_start_and_holds_no_token():
    notebook = json.loads(_notebook_path().read_text(encoding="utf-8"))
    cells = notebook["cells"]
    sources = ["".join(cell.get("source", [])) for cell in cells]
    code = [(i, sources[i]) for i, cell in enumerate(cells) if cell.get("cell_type") == "code"]
    prepare = [i for i, source in code if _is_prepare_source(source)]
    starts = [i for i, source in code if "start()" in source]
    assert prepare
    assert starts
    assert prepare[0] < starts[0]
    joined = "\n".join(sources)
    assert TOKEN not in joined
    assert re.findall(r"[\"'][A-Za-z0-9_-]{40,}[\"']", joined) == []
    # Personal private fork: badge + clone must point at krmtwre, never the upstream public repo.
    assert "colab.research.google.com/github/unslothai/unsloth/blob" not in joined
    assert "https://github.com/unslothai/unsloth.git" not in joined
    assert "colab.research.google.com/github/krmtwre/unsloth/blob/main/studio/Unsloth_Studio_Colab.ipynb" in joined
    setup = [i for i, source in code if "https://github.com/krmtwre/unsloth.git" in source]
    assert setup and setup[0] < prepare[0]
    setup_source = sources[setup[0]]
    assert '"GH_TOKEN"' in setup_source and "userdata.get" in setup_source
    assert "GIT_ASKPASS" in setup_source
    assert "subprocess.run([" in setup_source
    assert "shell=True" not in setup_source


def test_no_intent_legacy_quick_call_shape(monkeypatch, tmp_path):
    _stage_tmp(monkeypatch, tmp_path)
    calls = []
    tunnel = types.ModuleType("cloudflare_tunnel")
    tunnel.set_studio_tunnel_url_callback = lambda callback: calls.append(("callback", callback))
    tunnel.start_studio_tunnel = lambda port, **kw: calls.append((port, kw)) or QUICK_URL
    tunnel.start_named_studio_tunnel = lambda request: calls.append(("named", request)) or URL
    monkeypatch.setitem(sys.modules, "cloudflare_tunnel", tunnel)
    assert colab.start_cloudflare_tunnel(EXPECTED_PORT) == QUICK_URL
    assert calls == [("callback", colab._publish_cloudflare_url), (EXPECTED_PORT, {"managed_by": "colab"})]


def test_no_intent_quick_spawn_integration(monkeypatch, tmp_path):
    staged = _stage_real(monkeypatch, tmp_path, QUICK_LINES)
    try:
        assert colab.start_cloudflare_tunnel(EXPECTED_PORT) == QUICK_URL
        assert len(staged.spawns) == 1
        argv = staged.spawns[0][0][0]
        env = staged.spawns[0][1].get("env") or {}
        expected_argv = [BINARY, "tunnel", "--url", ct._origin_url("localhost", EXPECTED_PORT), "--no-autoupdate"]
        assert argv == expected_argv
        assert TOKEN not in str(env)
        assert "TUNNEL_TOKEN" not in env
        assert "CF_TUNNEL_TOKEN" not in env
        assert [event for event in staged.events if event[0] == "verify"] == [("verify", QUICK_URL)]
        assert staged.events.index(("verify", QUICK_URL)) < staged.events.index(("publish", QUICK_URL))
        assert _published_presets(staged) == [QUICK_URL]
        assert ct.get_studio_tunnel_status()["url"] == QUICK_URL
    finally:
        _teardown_real()
