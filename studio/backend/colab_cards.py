# SPDX-License-Identifier: AGPL-3.0-only
# Copyright 2026-present the Unsloth AI Inc. team. All rights reserved. See /studio/LICENSE.AGPL-3.0

"""HTML cards for the Colab notebook, split from colab.py (ratchet).

Re-exported by colab.py so existing names keep working there.
"""

import html


def _colab_login_html(username: str, password: str) -> str:
    """Notebook card with Colab admin credentials (shown once after auto-finalize)."""
    return f"""
    <div style="display: inline-block; padding: 20px; background: #ffffff; border: 2px solid #000000;
                border-radius: 12px; margin: 10px 0; font-family: system-ui, -apple-system, sans-serif;">
        <h2 style="color: #000000; margin: 0 0 12px 0; font-size: 22px; font-weight: 800;">
            Unsloth Studio Login (Colab)
        </h2>
        <p style="color: #333333; margin: 0 0 12px 0; font-size: 14px; font-weight: bold;">
            Log in as <code style="color: #000000 !important; background: #f3f3f3 !important;">{username}</code> with this password. This cell is visible only in
            your notebook session.
        </p>
        <p style="color: #333333; margin: 0; font-size: 14px; font-family: monospace; font-weight: bold;">
            Password: <code style="color: #000000 !important; background: #fff176 !important; border: 2px solid #000000; padding: 2px 6px; border-radius: 4px;">{password}</code>
        </p>
    </div>
    """


def _shareable_link_html(
    cloudflare_url: str,
    password: "str | None" = None,
    username: "str | None" = None,
) -> str:
    """Password sits under the link; the username is always the default admin, so it reads inline."""
    login_block = ""
    if password:
        login_block = f"""
        <p style="color: #000000; margin: 16px 0 0 0; font-size: 20px; font-weight: 800;">
            Password
        </p>
        <p style="margin: 6px 0 0 0;"><code style="display: inline-block; font-size: 24px;
            font-weight: 800; color: #000000 !important; background: #fff176 !important; border: 2px solid #000000;
            padding: 4px 10px; border-radius: 6px;">{password}</code></p>
        <p style="color: #666666; margin: 6px 0 0 0; font-size: 12px;">
            Log in as <code style="color: #000000 !important; background: #f3f3f3 !important;">{username}</code> with this password. Shown only in your
            notebook session, and never included in the shared link.
        </p>"""
    return f"""
    <div style="display: inline-block; padding: 20px; background: #ffffff; border: 2px solid #000000;
                border-radius: 12px; margin: 10px 0; font-family: system-ui, -apple-system, sans-serif;">
        <h2 style="color: #000000; margin: 0 0 12px 0; font-size: 26px; font-weight: 800;
                   display: flex; align-items: center; gap: 12px;">
            <img src="https://github.com/unslothai/unsloth/raw/main/studio/frontend/public/unsloth-gem.png"
                 height="48" style="display:block;">
            Shareable Unsloth Link is Ready!
        </h2>
        <a href="{cloudflare_url}" onclick="var w=window.open(this.href,'_blank');if(!w){{return true;}}return false;"
           style="display: inline-flex; align-items: center; gap: 10px; padding: 14px 28px;
                  background: #000000; color: white; text-decoration: none; border-radius: 8px;
                  font-weight: 800; font-size: 16px; cursor: pointer;">
            <svg xmlns="http://www.w3.org/2000/svg" width="18" height="18" viewBox="0 0 24 24" fill="white"><polygon points="5,3 19,12 5,21"/></svg>
            Open Unsloth Studio
        </a>
        <p style="color: #333333; margin: 12px 0 0 0; font-size: 14px; font-weight: bold;">
            This Cloudflare HTTPS link works from any device, so you can share it with anyone.
        </p>
        <p style="color: #333333; margin: 16px 0 0 0; font-size: 13px; font-family: monospace; font-weight: bold;">
            🔗 <a href="{cloudflare_url}" onclick="var w=window.open(this.href,'_blank');if(!w){{return true;}}return false;"
                  style="color: #000000; text-decoration: underline; cursor: pointer;">{cloudflare_url}</a>
        </p>{login_block}
    </div>
    """


def _named_link_html(cloudflare_url: str) -> str:
    """Stable named-tunnel card: preset URL only, no password and no shareable-link copy (Access-gated)."""
    safe_url = html.escape(cloudflare_url, quote=True)
    return f"""
    <div style="display: inline-block; padding: 20px; background: #ffffff; border: 2px solid #000000;
                border-radius: 12px; margin: 10px 0; font-family: system-ui, -apple-system, sans-serif;">
        <h2 style="color: #000000; margin: 0 0 12px 0; font-size: 26px; font-weight: 800;
                   display: flex; align-items: center; gap: 12px;">
            <img src="https://github.com/unslothai/unsloth/raw/main/studio/frontend/public/unsloth-gem.png"
                 height="48" style="display:block;">
            Unsloth Studio is Ready!
        </h2>
        <a href="{safe_url}" onclick="var w=window.open(this.href,'_blank');if(!w){{return true;}}return false;"
           style="display: inline-flex; align-items: center; gap: 10px; padding: 14px 28px;
                  background: #000000; color: white; text-decoration: none; border-radius: 8px;
                  font-weight: 800; font-size: 16px; cursor: pointer;">
            <svg xmlns="http://www.w3.org/2000/svg" width="18" height="18" viewBox="0 0 24 24" fill="white"><polygon points="5,3 19,12 5,21"/></svg>
            Open Unsloth Studio
        </a>
        <p style="color: #333333; margin: 12px 0 0 0; font-size: 14px; font-weight: bold;">
            Your stable Cloudflare hostname is ready. Sign in through your Cloudflare Access policy to open Unsloth Studio.
        </p>
        <p style="color: #333333; margin: 16px 0 0 0; font-size: 13px; font-family: monospace; font-weight: bold;">
            🔗 <a href="{safe_url}" onclick="var w=window.open(this.href,'_blank');if(!w){{return true;}}return false;"
                  style="color: #000000; text-decoration: underline; cursor: pointer;">{safe_url}</a>
        </p>
    </div>
    """


