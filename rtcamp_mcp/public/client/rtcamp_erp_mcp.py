#!/usr/bin/env python3
# /// script
# requires-python = ">=3.9"
# dependencies = []
# ///
"""
Connect an MCP client that launches local commands (Claude Desktop, Cursor, ...) to the ERP.

The ERP serves MCP over HTTP at <site>/mcp. This script is the local
command such clients start: it reads JSON-RPC messages from stdin, posts each one to the ERP with
the user's API key, and writes the ERP's replies to stdout. It needs only the Python standard
library, and the ERP serves it at /assets/rtcamp_mcp/client/rtcamp_erp_mcp.py:

    "rtcamp-erp": {
        "command": "uv",
        "args": ["run", "https://erp.example.com/assets/rtcamp_mcp/client/rtcamp_erp_mcp.py"],
        "env": {
            "RTCAMP_ERP_URL": "https://erp.example.com",
            "RTCAMP_ERP_API_KEY": "your-api-key",
            "RTCAMP_ERP_API_SECRET": "your-api-secret"
        }
    }

RTCAMP_ERP_URL is the site's address (or the full endpoint URL). RTCAMP_ERP_TIMEOUT optionally
sets how many seconds to wait for a reply.
"""

from __future__ import annotations

import json
import os
import re
import sys
import threading
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor

VERSION = "1.0.0"
ENDPOINT = "/mcp"
DEFAULT_TIMEOUT = 130  # a little longer than the ERP's own 120 s limit, so its error arrives first
MAX_PARALLEL = 4  # replies are written as they arrive, so a slow report does not hold up the rest
SERVER_ERROR = -32000  # JSON-RPC code for "the ERP could not be reached or refused the request"
REQUIRED = ("RTCAMP_ERP_URL", "RTCAMP_ERP_API_KEY", "RTCAMP_ERP_API_SECRET")

_write_lock = threading.Lock()


def main() -> None:
    try:
        settings = read_settings(os.environ)
    except ValueError as e:
        sys.exit(f"rtcamp-erp-mcp: {e}")

    try:
        with ThreadPoolExecutor(max_workers=MAX_PARALLEL) as pool:
            for line in sys.stdin.buffer:
                if line.strip():
                    pool.submit(relay, line, settings)
    except KeyboardInterrupt:
        pass


def read_settings(env) -> dict:
    """Return the endpoint, credentials and timeout from the environment."""
    missing = [name for name in REQUIRED if not env.get(name, "").strip()]
    if missing:
        raise ValueError(f"set {', '.join(missing)} in the MCP server's env")

    url = env["RTCAMP_ERP_URL"].strip().rstrip("/")
    if not url.startswith(("http://", "https://")):
        raise ValueError("RTCAMP_ERP_URL must start with https:// (or http:// for a local site)")
    if not urllib.parse.urlsplit(url).path:
        url += ENDPOINT  # the site's address was given, not the endpoint's

    try:
        timeout = float(env.get("RTCAMP_ERP_TIMEOUT") or DEFAULT_TIMEOUT)
    except ValueError:
        raise ValueError("RTCAMP_ERP_TIMEOUT must be a number of seconds") from None

    key, secret = env["RTCAMP_ERP_API_KEY"].strip(), env["RTCAMP_ERP_API_SECRET"].strip()
    return {"url": url, "authorization": f"token {key}:{secret}", "timeout": timeout}


def relay(line: bytes, settings: dict) -> None:
    """Forward one line from the client and write the reply, if any."""
    try:
        message = json.loads(line)
    except ValueError:
        write({"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "Parse error"}})
        return

    if isinstance(message, list):  # a batch: the ERP takes one message per request
        replies = [reply for reply in (forward(m, settings) for m in message) if reply is not None]
        if replies:
            write(replies)
    elif (reply := forward(message, settings)) is not None:
        write(reply)


def forward(message, settings: dict) -> dict | None:
    """Post one JSON-RPC message to the ERP and return its reply (None for notifications)."""
    if not isinstance(message, dict) or "method" not in message:
        return None  # the ERP never sends requests, so the client has nothing else to answer
    request_id = message.get("id")

    request = urllib.request.Request(
        settings["url"],
        data=json.dumps(message).encode(),
        method="POST",
        headers={
            "Authorization": settings["authorization"],
            "Content-Type": "application/json",
            "Accept": "application/json",
            "User-Agent": f"rtcamp-erp-mcp/{VERSION}",
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=settings["timeout"]) as response:
            body = response.read()
    except urllib.error.HTTPError as e:
        body = e.read()
        if (reply := json_rpc_reply(body)) is not None:  # MCP errors arrive as HTTP 400
            return reply
        problem = describe_http_error(e.code, body)
    except OSError as e:  # connection refused, unknown host, TLS failure, timeout
        problem = f"Could not reach the ERP at {settings['url']}: {getattr(e, 'reason', None) or e}"
    else:
        if request_id is None:
            return None  # a notification, accepted with an empty HTTP 202
        if (reply := json_rpc_reply(body)) is not None:
            return reply
        problem = f"{settings['url']} did not answer with MCP. Check RTCAMP_ERP_URL."

    log(problem)
    if request_id is None:
        return None
    return {"jsonrpc": "2.0", "id": request_id, "error": {"code": SERVER_ERROR, "message": problem}}


def json_rpc_reply(body: bytes) -> dict | None:
    try:
        reply = json.loads(body)
    except ValueError:
        return None
    return reply if isinstance(reply, dict) and reply.get("jsonrpc") == "2.0" else None


def describe_http_error(status: int, body: bytes) -> str:
    """Explain a Frappe error reply, with a hint for the usual set-up mistakes."""
    if status == 401:
        detail = "Check RTCAMP_ERP_API_KEY and RTCAMP_ERP_API_SECRET."
    elif status == 403:
        detail = server_message(body) or "Your user needs the Crema User role."
    elif status == 404 or (status == 417 and "Failed to get method" in server_message(body)):
        detail = "Check RTCAMP_ERP_URL, and that the rtcamp_mcp app is installed on that site."
    else:
        detail = server_message(body)
    return f"The ERP refused the request (HTTP {status}). {detail}".strip()


def server_message(body: bytes) -> str:
    """The first message in a Frappe error reply, as plain text."""
    try:
        messages = json.loads(json.loads(body)["_server_messages"])
        text = json.loads(messages[0])["message"]
    except (ValueError, KeyError, IndexError, TypeError):
        return ""
    text = " ".join(re.sub(r"<[^>]+>", " ", str(text)).split())
    return re.sub(r" ([.,;:!?])", r"\1", text)


def write(message) -> None:
    data = json.dumps(message).encode() + b"\n"
    with _write_lock:
        sys.stdout.buffer.write(data)
        sys.stdout.buffer.flush()


def log(text: str) -> None:
    print(f"rtcamp-erp-mcp: {text}", file=sys.stderr, flush=True)


if __name__ == "__main__":
    main()
