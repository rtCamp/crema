"""
Let MCP clients such as Claude Code register with an http://localhost sign-in callback.

Claude Code receives the OAuth code through a listener on the user's own machine, at
http://localhost:<port>/callback. On a site that is not in developer mode, Frappe's dynamic
client registration only accepts https callbacks or loopback IP addresses (http://127.0.0.1), so
it refuses localhost, which is a hostname. OAuth for native apps (RFC 8252) allows both forms.

This module takes over Frappe's registration endpoint (see override_whitelisted_methods in
hooks.py) for one case only: every callback is https or loopback, and at least one is
http://localhost. Frappe's own checks still run on the metadata, with localhost in its 127.0.0.1
form, and Frappe creates the client. This works the same whether or not the site is in developer
mode. Every other registration goes to Frappe's register_client unchanged.

Because both registration URLs lead here, this is also where registration is rate-limited: it
needs no login, and Frappe's own endpoint has no limit. The limit is set in Crema Settings and read
on every registration. Frappe's rate limiter counts per IP address. Frappe 16 also counts per
requested URL, so a client using both URLs gets a count for each; newer Frappe keeps one count for
this function, whichever URL or API version reached it.
"""

import ipaddress
from urllib.parse import urlsplit

import frappe
from frappe.integrations import oauth2
from frappe.integrations.utils import (
    OAuth2DynamicClientMetadata,
    create_new_oauth_client,
    validate_dynamic_client_metadata,
)
from frappe.rate_limiter import rate_limit
from pydantic import ValidationError
from werkzeug import Response
from werkzeug.exceptions import NotFound

from rtcamp_mcp.mcp.settings import get_setting

LOCALHOST = "localhost"
LOOPBACK_IP = "127.0.0.1"


# Guests must reach it: clients register before anyone signs in, as with Frappe's register_client,
# which it replaces and is whitelisted the same way.
@frappe.whitelist(allow_guest=True, methods=["POST"])  # nosemgrep
@rate_limit(limit=lambda: get_setting("max_client_registrations_per_hour"), seconds=60 * 60)
def register_client():
    """Frappe's dynamic client registration, also accepting http://localhost callbacks."""
    data = frappe.request.get_json(silent=True)
    if not _has_localhost_callback(data):
        return oauth2.register_client()

    if not frappe.get_cached_value("OAuth Settings", "OAuth Settings", "enable_dynamic_client_registration"):
        raise NotFound

    try:
        client = OAuth2DynamicClientMetadata.model_validate(data)
        as_loopback_ip = OAuth2DynamicClientMetadata.model_validate(
            {**data, "redirect_uris": [_with_loopback_ip(uri) for uri in data["redirect_uris"]]}
        )
    except ValidationError as e:
        return _error(str(e))

    if error := validate_dynamic_client_metadata(as_loopback_ip):
        return _error(error)

    return _registered(create_new_oauth_client(client))


def _has_localhost_callback(data) -> bool:
    """Whether every callback in `data` is https or loopback, and one is http://localhost."""
    uris = data.get("redirect_uris") if isinstance(data, dict) else None
    if not isinstance(uris, list) or not uris or not all(isinstance(uri, str) for uri in uris):
        return False

    try:
        parts = [urlsplit(uri) for uri in uris]
    except ValueError:
        return False  # malformed; Frappe's register_client reports it
    if not all(p.scheme == "https" or (p.scheme == "http" and _is_loopback(p.hostname)) for p in parts):
        return False
    return any(p.scheme == "http" and p.hostname == LOCALHOST for p in parts)


def _is_loopback(host: str | None) -> bool:
    if host == LOCALHOST:
        return True
    try:
        return ipaddress.ip_address(host or "").is_loopback
    except ValueError:
        return False


def _with_loopback_ip(uri: str) -> str:
    """`uri` with http://localhost replaced by http://127.0.0.1, for Frappe's checks."""
    parts = urlsplit(uri)
    if parts.scheme != "http" or parts.hostname != LOCALHOST:
        return uri
    try:
        port = f":{parts.port}" if parts.port else ""
    except ValueError:
        return uri  # an invalid port, which the metadata check reports
    return parts._replace(netloc=f"{LOOPBACK_IP}{port}").geturl()


def _registered(doc) -> Response:
    """The registration response, built as Frappe's register_client builds it."""
    data = {
        "client_id": doc.client_id,
        "client_secret": doc.client_secret,
        "client_id_issued_at": doc.client_id_issued_at(),
        "client_secret_expires_at": 0,
        "client_name": doc.app_name,
        "client_uri": doc.client_uri,
        "grant_types": ["authorization_code"],
        "response_types": ["code"],
        "logo_uri": doc.logo_uri,
        "tos_uri": doc.tos_uri,
        "policy_uri": doc.policy_uri,
        "software_id": doc.software_id,
        "software_version": doc.software_version,
        "scope": doc.scopes,
        "redirect_uris": doc.redirect_uris.split("\n") if doc.redirect_uris else None,
        "contacts": doc.contacts.split("\n") if doc.contacts else None,
    }
    if doc.is_public_client():
        del data["client_secret"]
    return _json({key: value for key, value in data.items() if value is not None}, 201)


def _error(description: str) -> Response:
    return _json({"error": "invalid_client_metadata", "error_description": description}, 400)


def _json(data: dict, status: int) -> Response:
    return Response(frappe.as_json(data), status=status, mimetype="application/json")
