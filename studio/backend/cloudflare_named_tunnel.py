# SPDX-License-Identifier: AGPL-3.0-only
# Copyright 2026-present the Unsloth AI Inc. team. All rights reserved. See /studio/LICENSE.AGPL-3.0

"""Remotely-managed named-tunnel config: DTO, .cloudflared parser, resolver, spawn builder.

The token is the only secret and reaches cloudflared exclusively through the child
environment variable ``TUNNEL_TOKEN``; it never appears in argv, files, reprs, or errors.
``source`` records the tier that supplied the public URL: explicit, env, or file.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Dict, List, Mapping, Optional, Tuple
from urllib.parse import urlsplit

DEFAULT_ORIGIN_PORT = 8888
REDACTED_SECRET = "***"
TOKEN_ENV_KEY = "TUNNEL_TOKEN"
CF_TOKEN_ENV_KEY = "CF_TUNNEL_TOKEN"

_ENV_TOKEN_PRIMARY = CF_TOKEN_ENV_KEY
_ENV_TOKEN_FALLBACK = "TUNNEL_TOKEN"
_ENV_URL_PRIMARY = "CF_TUNNEL_URL"
_ENV_URL_FALLBACK = "CF_TUNNEL_HOSTNAME"
_CLOUDFLARED_FILENAME = ".cloudflared"
_STUDIO_HOST_LABEL = "studio"
_SCHEME_SEPARATOR = "://"
_PORT_MIN = 1
_PORT_MAX = 65535
_HTTPS_DEFAULT_PORT = 443
_SOURCE_EXPLICIT = "explicit"
_SOURCE_ENV = "env"
_SOURCE_FILE = "file"
_HOST_LABEL_RE = re.compile(r"^[a-z0-9]([a-z0-9-]*[a-z0-9])?$")
_HOST_MAX_LENGTH = 253
_HOST_LABEL_MAX_LENGTH = 63


class NamedTunnelConfigError(ValueError):
    """Token-free refusal for incomplete or invalid named-tunnel configuration."""


def _coerce_port(value, message):
    if isinstance(value, bool) or not isinstance(value, int):
        raise NamedTunnelConfigError(message)
    if not _PORT_MIN <= value <= _PORT_MAX:
        raise NamedTunnelConfigError(message)
    return value


def _clean_identifier(value, message):
    if not isinstance(value, str):
        raise NamedTunnelConfigError(message)
    text = value.strip()
    if any(character.isspace() for character in text):
        raise NamedTunnelConfigError(message)
    return text


def _validate_token(token):
    message = "named tunnel token must be non-empty and contain no whitespace"
    if not isinstance(token, str) or not token.strip():
        raise NamedTunnelConfigError(message)
    if any(character.isspace() for character in token):
        raise NamedTunnelConfigError(message)
    return token


def _normalize_public_url(value, allow_bare_host=False):
    if not isinstance(value, str) or not value.strip():
        raise NamedTunnelConfigError("public_url must be an https URL with a host")
    text = value.strip()
    if any(character.isspace() for character in text):
        raise NamedTunnelConfigError("public_url must be an https URL with a host")
    candidate = text
    if _SCHEME_SEPARATOR not in candidate:
        if not allow_bare_host:
            raise NamedTunnelConfigError("public_url must be an https URL with a host")
        candidate = "https://" + candidate.lstrip("/")
    return _https_url_from_candidate(candidate)


def _validate_host(hostname):
    message = "public_url host is invalid"
    if not hostname or len(hostname) > _HOST_MAX_LENGTH:
        raise NamedTunnelConfigError(message)
    for label in hostname.lower().split("."):
        if not label or len(label) > _HOST_LABEL_MAX_LENGTH or not _HOST_LABEL_RE.match(label):
            raise NamedTunnelConfigError(message)


def _https_url_from_candidate(candidate):
    try:
        parts = urlsplit(candidate)
        hostname = parts.hostname
        port = parts.port
    except ValueError:
        raise NamedTunnelConfigError("public_url is invalid") from None
    if parts.scheme.lower() != "https" or parts.username or parts.password:
        raise NamedTunnelConfigError("public_url must be an https URL without credentials")
    if parts.query or parts.fragment or parts.path not in ("", "/"):
        raise NamedTunnelConfigError("public_url must not contain a query, fragment, or path")
    if not hostname:
        raise NamedTunnelConfigError("public_url must be an https URL with a host")
    _validate_host(hostname)
    if port is not None and not _PORT_MIN <= port <= _PORT_MAX:
        raise NamedTunnelConfigError("public_url port is invalid")
    if port is not None and port != _HTTPS_DEFAULT_PORT:
        return f"https://{hostname}:{port}"
    return f"https://{hostname}"


@dataclass(frozen=True, repr=False)
class NamedTunnelConfig:
    """One remotely-managed tunnel: secret token plus its preset public URL."""

    token: str
    public_url: str
    tunnel_id: str = ""
    origin_port: int = DEFAULT_ORIGIN_PORT
    source: str = ""

    def __post_init__(self):
        object.__setattr__(self, "token", _validate_token(self.token))
        object.__setattr__(self, "public_url", _normalize_public_url(self.public_url))
        object.__setattr__(self, "tunnel_id", _clean_identifier(self.tunnel_id, "tunnel_id is invalid"))
        port_message = "origin_port must be an integer between 1 and 65535"
        object.__setattr__(self, "origin_port", _coerce_port(self.origin_port, port_message))
        if not isinstance(self.source, str):
            raise NamedTunnelConfigError("source is invalid")
        object.__setattr__(self, "source", self.source.strip().lower())

    def __repr__(self):
        return (
            f"NamedTunnelConfig(token='{REDACTED_SECRET}', public_url={self.public_url!r}, "
            f"tunnel_id={self.tunnel_id!r}, origin_port={self.origin_port!r}, source={self.source!r})"
        )

    def __str__(self):
        return self.__repr__()


@dataclass(frozen=True)
class ParsedCloudflaredFile:
    """Non-secret fields read from a .cloudflared file; ``public_url`` may be None."""

    tunnel_id: str = ""
    domain: str = ""
    public_url: Optional[str] = None
    origin_port: int = DEFAULT_ORIGIN_PORT


def domain_from_hostname_or_url(value):
    """Apex domain for a hostname/URL: strips scheme, port, path, and one leading ``studio.``."""
    if not isinstance(value, str) or not value.strip():
        return ""
    text = value.strip()
    if _SCHEME_SEPARATOR in text:
        try:
            host = urlsplit(text).hostname or ""
        except ValueError:
            return ""
    else:
        host = _strip_host_port(text.split("/")[0].split("@")[-1])
    host = host.strip().lower().rstrip(".")
    prefix = _STUDIO_HOST_LABEL + "."
    if host.startswith(prefix):
        host = host[len(prefix):]
    return host.rstrip(".")


def _strip_host_port(host):
    if host.startswith("["):
        return host[1:].split("]")[0]
    return host.split(":")[0]


def _unquote(value):
    if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
        return value[1:-1].strip()
    return value


def _parse_cloudflared_values(text):
    values = {}
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, raw_value = line.partition("=")
        values[key.strip().lower()] = _unquote(raw_value.strip())
    return values


def _parse_file_port(raw_value):
    if raw_value is None:
        return DEFAULT_ORIGIN_PORT
    message = "Port in the .cloudflared file must be an integer between 1 and 65535"
    try:
        port = int(raw_value, 10)
    except (TypeError, ValueError):
        raise NamedTunnelConfigError(message) from None
    return _coerce_port(port, message)


def _public_url_from_values(values, domain):
    explicit = values.get("url") or values.get("hostname") or ""
    if explicit:
        return _normalize_public_url(explicit, allow_bare_host=True)
    if domain:
        return _normalize_public_url(f"https://{_STUDIO_HOST_LABEL}.{domain}")
    return None


def parse_cloudflared_file(path):
    """Parsed file, or None when the file is missing. A present-but-empty file parses empty."""
    target = Path(path)
    if not target.is_file():
        return None
    try:
        text = target.read_text(encoding="utf-8", errors="replace")
    except OSError:
        raise NamedTunnelConfigError("could not read the .cloudflared file") from None
    values = _parse_cloudflared_values(text)
    tunnel_id = _clean_identifier(values.get("tunnel_id", ""), "Tunnel_ID in the .cloudflared file is invalid")
    domain = domain_from_hostname_or_url(values.get("domain", ""))
    return ParsedCloudflaredFile(
        tunnel_id=tunnel_id,
        domain=domain,
        public_url=_public_url_from_values(values, domain),
        origin_port=_parse_file_port(values.get("port")),
    )


def redact_secret(text, secret):
    """Replace every occurrence of ``secret`` in ``text`` with ``***``."""
    if not text or not secret:
        return text
    return text.replace(secret, REDACTED_SECRET)


def build_named_spawn(binary, config, protocol=None):
    """``(argv, env)`` for ``cloudflared tunnel run``; the token travels only in ``env``."""
    if not isinstance(config, NamedTunnelConfig):
        raise NamedTunnelConfigError("a named tunnel config is required")
    if not isinstance(binary, str) or not binary.strip():
        raise NamedTunnelConfigError("cloudflared binary path is required")
    argv = [binary, "tunnel", "run", "--no-autoupdate"]
    if protocol:
        argv += ["--protocol", protocol]
    env = dict(os.environ)
    env[TOKEN_ENV_KEY] = config.token
    env.pop(CF_TOKEN_ENV_KEY, None)
    return argv, env


def default_cloudflared_path():
    """Repo-root ``.cloudflared``: this module lives at ``studio/backend/`` under the root."""
    return Path(__file__).resolve().parents[2] / _CLOUDFLARED_FILENAME


def _env_text(env, primary, fallback):
    for name in (primary, fallback):
        raw_value = env.get(name)
        if raw_value is None:
            continue
        text = str(raw_value).strip()
        if text:
            return text
    return ""


def _env_public_url(env):
    raw_value = _env_text(env, _ENV_URL_PRIMARY, _ENV_URL_FALLBACK)
    if not raw_value:
        return None
    return _normalize_public_url(raw_value, allow_bare_host=True)


def _explicit_resolved(config):
    if not isinstance(config, NamedTunnelConfig):
        raise NamedTunnelConfigError("explicit named tunnel config is invalid")
    if config.source == _SOURCE_EXPLICIT:
        return config
    return replace(config, source=_SOURCE_EXPLICIT)


def _url_side(env_url, parsed):
    if env_url is not None:
        return env_url, _SOURCE_ENV
    if parsed is not None and parsed.public_url is not None:
        return parsed.public_url, _SOURCE_FILE
    raise NamedTunnelConfigError(
        "named tunnel token is set but no public URL is configured; set the CF_TUNNEL_URL "
        "Secret (CF_TUNNEL_HOSTNAME also accepted) or a .cloudflared Domain/Hostname entry "
        "(in Colab, the CF_DOMAIN Secret is bridged into .cloudflared by the prepare cell)"
    )


def _parsed_file_lenient(path):
    try:
        return parse_cloudflared_file(path)
    except NamedTunnelConfigError:
        return None


def _build_resolved(token, public_url, source, parsed):
    return NamedTunnelConfig(
        token=token,
        public_url=public_url,
        tunnel_id=parsed.tunnel_id if parsed is not None else "",
        origin_port=parsed.origin_port if parsed is not None else DEFAULT_ORIGIN_PORT,
        source=source,
    )


def resolve_named_tunnel_config(explicit_config=None, env=None, cloudflared_path=None):
    """Precedence explicit > env > .cloudflared file > None; incomplete intent fails closed."""
    if explicit_config is not None:
        return _explicit_resolved(explicit_config)
    source_env = os.environ if env is None else env
    token = _env_text(source_env, _ENV_TOKEN_PRIMARY, _ENV_TOKEN_FALLBACK)
    env_url = _env_public_url(source_env)
    target_path = default_cloudflared_path() if cloudflared_path is None else cloudflared_path
    if token and env_url is not None:
        # Env-complete config never fails on file contents; the file only enriches when parseable.
        return _build_resolved(token, env_url, _SOURCE_ENV, _parsed_file_lenient(target_path))
    parsed = parse_cloudflared_file(target_path)
    if not token and env_url is None and parsed is None:
        return None
    if not token:
        raise NamedTunnelConfigError(
            "named tunnel is configured but the CF_TUNNEL_TOKEN Secret is missing; set "
            "CF_TUNNEL_TOKEN (TUNNEL_TOKEN env also accepted) or remove the named configuration"
        )
    public_url, source = _url_side(env_url, parsed)
    return _build_resolved(token, public_url, source, parsed)


def materialize_cloudflared_file(path, tunnel_id, domain):
    """Write ``Tunnel_ID``/``Domain`` only when missing and both values present; never the token."""
    target = Path(path)
    clean_id = tunnel_id.strip() if isinstance(tunnel_id, str) else ""
    clean_domain = domain_from_hostname_or_url(domain)
    if not clean_id or not clean_domain:
        return False
    if any(character.isspace() for character in clean_id):
        return False
    if any(character.isspace() for character in clean_domain):
        return False
    if target.exists():
        return False
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        with open(target, "x", encoding="utf-8") as handle:
            handle.write(f"Tunnel_ID={clean_id}\nDomain={clean_domain}\n")
    except OSError:
        return False
    return True
