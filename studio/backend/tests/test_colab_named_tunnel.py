# SPDX-License-Identifier: AGPL-3.0-only
# Copyright 2026-present the Unsloth AI Inc. team. All rights reserved. See /studio/LICENSE.AGPL-3.0

"""Colab named-tunnel wiring: resolver/port/bootstrap gates and the named card. Dummies only."""

import sys
import types
from types import SimpleNamespace

import colab
import pytest
from cloudflare_tunnel import StartStudioTunnelRequest

TOKEN = "dummy-token-for-tests-only"
URL = "https://studio.example.com"
QUICK_URL = "https://share.trycloudflare.com"
TUNNEL_ID = "00000000-0000-4000-8000-000000000000"
DOMAIN = "example.com"
PASSWORD = "alpha-beta-gamma-delta"


def _clear_named_env(monkeypatch):
    for name in ("CF_TUNNEL_TOKEN", "TUNNEL_TOKEN", "CF_TUNNEL_URL", "CF_TUNNEL_HOSTNAME"):
        monkeypatch.delenv(name, raising=False)


def _use_tmp_cloudflared(monkeypatch, tmp_path, text=None):
    path = tmp_path / ".cloudflared"
    if text is not None:
        path.write_text(text, encoding="utf-8")
    monkeypatch.setattr("cloudflare_named_tunnel.default_cloudflared_path", lambda: path)
    return path


def _install_fake_tunnel(monkeypatch):
    calls = []
    tunnel = types.ModuleType("cloudflare_tunnel")
    tunnel.StartStudioTunnelRequest = StartStudioTunnelRequest
    tunnel.set_studio_tunnel_url_callback = lambda callback: calls.append(("callback", callback))

    def quick(port, **kwargs):
        calls.append(("quick", port, kwargs))
        return QUICK_URL

    def named(request):
        calls.append(("named", request))
        return request.named_config.public_url

    tunnel.start_studio_tunnel = quick
    tunnel.start_named_studio_tunnel = named
    monkeypatch.setitem(sys.modules, "cloudflare_tunnel", tunnel)
    return calls


def _capture_warnings(monkeypatch):
    warnings = []
    monkeypatch.setattr(colab.logger, "warning", lambda msg, **_kw: warnings.append(str(msg)))
    return warnings


def _stage(monkeypatch, tmp_path, text=None):
    _clear_named_env(monkeypatch)
    _use_tmp_cloudflared(monkeypatch, tmp_path, text)
    monkeypatch.setattr(colab, "_bootstrap_password_pending", lambda: False)
    return _install_fake_tunnel(monkeypatch)


def test_no_intent_uses_quick_call_shape(monkeypatch, tmp_path):
    calls = _stage(monkeypatch, tmp_path)
    assert colab.start_cloudflare_tunnel(8888) == QUICK_URL
    assert calls == [("callback", colab._publish_cloudflare_url), ("quick", 8888, {"managed_by": "colab"})]


def test_named_env_only_reaches_start_named(monkeypatch, tmp_path):
    calls = _stage(monkeypatch, tmp_path)
    monkeypatch.setenv("CF_TUNNEL_TOKEN", TOKEN)
    monkeypatch.setenv("CF_TUNNEL_URL", URL)
    assert colab.start_cloudflare_tunnel(8888) == URL
    named = [entry for entry in calls if entry[0] == "named"]
    assert len(named) == 1
    request = named[0][1]
    assert request.port == 8888
    assert request.managed_by == "colab"
    assert request.named_config.public_url == URL
    assert [entry for entry in calls if entry[0] == "quick"] == []


def test_named_file_reaches_start_named(monkeypatch, tmp_path):
    text = f"Tunnel_ID={TUNNEL_ID}\nDomain={DOMAIN}\n"
    calls = _stage(monkeypatch, tmp_path, text)
    monkeypatch.setenv("CF_TUNNEL_TOKEN", TOKEN)
    assert colab.start_cloudflare_tunnel(8888) == URL
    request = [entry for entry in calls if entry[0] == "named"][0][1]
    assert request.named_config.tunnel_id == TUNNEL_ID


def test_bootstrap_pending_blocks_named_spawn(monkeypatch, tmp_path):
    calls = _stage(monkeypatch, tmp_path)
    monkeypatch.setattr(colab, "_bootstrap_password_pending", lambda: True)
    monkeypatch.setenv("CF_TUNNEL_TOKEN", TOKEN)
    monkeypatch.setenv("CF_TUNNEL_URL", URL)
    assert colab.start_cloudflare_tunnel(8888) is None
    assert calls == []


def test_file_present_missing_token_fail_closed(monkeypatch, tmp_path):
    text = f"Tunnel_ID={TUNNEL_ID}\nDomain={DOMAIN}\n"
    calls = _stage(monkeypatch, tmp_path, text)
    warnings = _capture_warnings(monkeypatch)
    assert colab.start_cloudflare_tunnel(8888) is None
    assert calls == []
    assert any("CF_TUNNEL_TOKEN" in message for message in warnings)


def test_token_only_names_missing_url_side(monkeypatch, tmp_path):
    calls = _stage(monkeypatch, tmp_path)
    warnings = _capture_warnings(monkeypatch)
    monkeypatch.setenv("CF_TUNNEL_TOKEN", TOKEN)
    assert colab.start_cloudflare_tunnel(8888) is None
    assert calls == []
    joined = "\n".join(warnings)
    assert "CF_TUNNEL_URL" in joined
    assert TOKEN not in joined


def test_port_mismatch_refused(monkeypatch, tmp_path):
    text = f"Tunnel_ID={TUNNEL_ID}\nDomain={DOMAIN}\nPort=9001\n"
    calls = _stage(monkeypatch, tmp_path, text)
    warnings = _capture_warnings(monkeypatch)
    monkeypatch.setenv("CF_TUNNEL_TOKEN", TOKEN)
    monkeypatch.setenv("CF_TUNNEL_URL", URL)
    assert colab.start_cloudflare_tunnel(8888) is None
    assert calls == []
    joined = "\n".join(warnings)
    assert "9001" in joined
    assert "8888" in joined


def test_actual_port_auto_increment_refused(monkeypatch, tmp_path):
    calls = _stage(monkeypatch, tmp_path)
    warnings = _capture_warnings(monkeypatch)
    monkeypatch.setenv("CF_TUNNEL_TOKEN", TOKEN)
    monkeypatch.setenv("CF_TUNNEL_URL", URL)
    assert colab.start_cloudflare_tunnel(8889) is None
    assert calls == []
    joined = "\n".join(warnings)
    assert "8888" in joined
    assert "8889" in joined


def test_healthy_fast_path_funnels_named_config(monkeypatch, tmp_path):
    _stage(monkeypatch, tmp_path)
    monkeypatch.setenv("CF_TUNNEL_TOKEN", TOKEN)
    monkeypatch.setenv("CF_TUNNEL_URL", URL)
    shown = []
    monkeypatch.setattr(colab, "_is_studio_healthy", lambda port: True)
    monkeypatch.setattr(colab, "_finalize_colab_admin_password", lambda: None)
    monkeypatch.setattr(colab, "_show_and_embed", lambda port, **kw: shown.append((port, kw)))
    monkeypatch.setattr(colab, "_stop_cloudflare_tunnel", lambda: None)

    def interrupt(_seconds):
        raise KeyboardInterrupt

    monkeypatch.setattr("time.sleep", interrupt)
    colab.start(8888, cloudflare=True)
    assert shown[0][0] == 8888
    assert shown[0][1]["cloudflare_url"] == URL


def _capture_cards(monkeypatch):
    displayed = []
    fake_display = SimpleNamespace(
        HTML=lambda html: SimpleNamespace(html=html),
        display=lambda obj: displayed.append(obj.html),
    )
    monkeypatch.setitem(sys.modules, "IPython", SimpleNamespace(display=fake_display))
    monkeypatch.setitem(sys.modules, "IPython.display", fake_display)
    monkeypatch.setattr(colab, "get_colab_url", lambda port: "https://8888-test.prod.colab.dev/")
    monkeypatch.setattr(colab, "_is_colab_runtime", lambda: True)
    monkeypatch.setattr(colab, "show_link", lambda *args, **kwargs: None)
    monkeypatch.setattr(colab, "_embed_kernel_port_iframe", lambda port: True)
    return displayed


def test_named_card_has_url_no_password_no_shareable(monkeypatch, tmp_path):
    text = f"Tunnel_ID={TUNNEL_ID}\nDomain={DOMAIN}\n"
    _stage(monkeypatch, tmp_path, text)
    monkeypatch.setenv("CF_TUNNEL_TOKEN", TOKEN)
    displayed = _capture_cards(monkeypatch)
    colab._show_and_embed(8888, cloudflare_url=URL, colab_login=("unsloth", PASSWORD))
    assert displayed
    assert URL in displayed[0]
    assert PASSWORD not in displayed[0]
    assert "Shareable" not in displayed[0]
    assert "share it with anyone" not in displayed[0].lower()
    # Owner-only second card is intentional: the named link card never carries the password,
    # but the notebook owner still needs their Studio password from the separate login card.
    if len(displayed) > 1:
        assert len(displayed) == 2
        assert "Unsloth Studio Login (Colab)" in displayed[1]
        assert PASSWORD in displayed[1]


def test_quick_card_unchanged_without_named_intent(monkeypatch, tmp_path):
    _stage(monkeypatch, tmp_path)
    displayed = _capture_cards(monkeypatch)
    colab._show_and_embed(8888, cloudflare_url=QUICK_URL, colab_login=("unsloth", PASSWORD))
    assert displayed
    assert "Shareable Unsloth Link is Ready!" in displayed[0]
    assert PASSWORD in displayed[0]


def test_resolver_error_with_named_url_renders_named_card(monkeypatch, tmp_path):
    text = f"Tunnel_ID={TUNNEL_ID}\nDomain={DOMAIN}\n"
    _stage(monkeypatch, tmp_path, text)
    warnings = _capture_warnings(monkeypatch)
    displayed = _capture_cards(monkeypatch)
    colab._show_and_embed(8888, cloudflare_url=URL, colab_login=("unsloth", PASSWORD))
    assert displayed
    assert URL in displayed[0]
    assert "Shareable" not in displayed[0]
    assert PASSWORD not in displayed[0]
    assert TOKEN not in "\n".join(warnings)


def test_named_link_html_escapes_url(monkeypatch, tmp_path):
    html = colab._named_link_html('https://studio.example.com/"><script>alert(1)</script>')
    assert '"><script>' not in html
    assert "&quot;" in html
    assert "&lt;script&gt;" in html


def test_resolver_error_falls_back_to_quick_card(monkeypatch, tmp_path):
    text = f"Tunnel_ID={TUNNEL_ID}\nDomain={DOMAIN}\n"
    _stage(monkeypatch, tmp_path, text)
    displayed = _capture_cards(monkeypatch)
    colab._show_and_embed(8888, cloudflare_url=QUICK_URL, colab_login=("unsloth", PASSWORD))
    assert displayed
    assert "Shareable Unsloth Link is Ready!" in displayed[0]
