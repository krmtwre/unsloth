# SPDX-License-Identifier: AGPL-3.0-only
# Copyright 2026-present the Unsloth AI Inc. team. All rights reserved. See /studio/LICENSE.AGPL-3.0

"""cloudflared binary download + archive extraction, split from cloudflare_tunnel.py (ratchet).

Re-exported by cloudflare_tunnel.py so existing names keep working there.
"""

from __future__ import annotations

import logging
import os
import shutil
import time
from pathlib import Path
from typing import Optional

_DOWNLOAD_TIMEOUT = 60

_DOWNLOAD_ATTEMPTS = 3
_COPY_CHUNK = 1 << 16

def _download(
    url: str,
    dest: Path,
    *,
    attempts: int = _DOWNLOAD_ATTEMPTS,
    timeout: float = _DOWNLOAD_TIMEOUT,
) -> bool:
    """Attempts share one budget, and terminal errors skip the pauses that would delay the launch banner."""
    import socket
    import ssl
    import tempfile
    import urllib.error
    import urllib.request

    deadline = time.monotonic() + timeout
    last_error: Optional[BaseException] = None
    for attempt in range(1, attempts + 1):
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            break
        tmp_path: Optional[Path] = None
        # Set only where the failure is known to be the transfer: ENOSPC and ENETUNREACH both arrive
        # as bare OSError.
        transfer_exc: Optional[BaseException] = None
        try:
            dest.parent.mkdir(parents = True, exist_ok = True)
            with tempfile.NamedTemporaryFile(
                prefix = dest.name + ".tmp-", dir = dest.parent, delete = False
            ) as handle:
                tmp_path = Path(handle.name)
                # GitHub's CDN 403s the default Python-urllib User-Agent.
                req = urllib.request.Request(url, headers = {"User-Agent": "unsloth-studio"})
                try:
                    response = urllib.request.urlopen(req, timeout = remaining)
                except Exception as exc:
                    transfer_exc = exc
                    raise
                with response:
                    while True:
                        try:
                            chunk = response.read(_COPY_CHUNK)
                        except Exception as exc:
                            transfer_exc = exc
                            raise
                        if not chunk:
                            break
                        handle.write(chunk)
            if tmp_path.stat().st_size == 0:
                transfer_exc = RuntimeError("empty download")
                raise transfer_exc
            os.replace(tmp_path, dest)
            return True
        except Exception as exc:
            last_error = exc
            if tmp_path is not None:
                try:
                    tmp_path.unlink(missing_ok = True)
                except Exception:
                    pass
            reason = getattr(exc, "reason", None)
            resolver = exc if isinstance(exc, socket.gaierror) else reason
            terminal = (
                exc is not transfer_exc
                or isinstance(exc, TimeoutError)
                or isinstance(reason, TimeoutError)
                # A verdict on the peer; its SSLError siblings are transfers that failed.
                or isinstance(exc, ssl.SSLCertVerificationError)
                or isinstance(reason, ssl.SSLCertVerificationError)
                # EAI_AGAIN is the resolver asking to be tried again; the rest are answers.
                or (isinstance(resolver, socket.gaierror) and resolver.errno != socket.EAI_AGAIN)
                or (
                    isinstance(exc, urllib.error.HTTPError)
                    and 400 <= exc.code < 500
                    and exc.code not in (408, 429)
                )
            )
            if terminal or attempt >= attempts:
                break
            pause = 1.5 * attempt
            if time.monotonic() + pause >= deadline:
                break
            time.sleep(pause)
    logging.getLogger(__name__).warning(
        "could not download cloudflared from %s (%s); install cloudflared on PATH "
        "to use a public tunnel",
        url,
        last_error,
    )
    return False


def _extract_tgz_member(tgz_path: Path, dest: Path) -> bool:
    """Extract just the `cloudflared` member from a darwin .tgz to dest. Rejects absolute paths and
    `..` traversal so a hostile archive cannot write outside dest. Best-effort -> bool."""
    import tarfile
    try:
        with tarfile.open(tgz_path, "r:gz") as tar:
            member = None
            for m in tar.getmembers():
                if not m.isfile() or os.path.basename(m.name) != "cloudflared":
                    continue
                if m.name.startswith("/") or ".." in Path(m.name).parts:
                    continue
                member = m
                break
            if member is None:
                return False
            src = tar.extractfile(member)
            if src is None:
                return False
            with src, open(dest, "wb") as out:
                shutil.copyfileobj(src, out)
        return True
    except Exception:
        return False


