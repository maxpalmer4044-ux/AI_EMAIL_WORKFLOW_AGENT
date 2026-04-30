#!/usr/bin/env python3
"""Read-only Gmail sync for the email triage dashboard.

This uses Google's OAuth installed-app flow with a local loopback callback and
only standard Python libraries. Tokens are stored locally in .tokens/.
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import html
import json
import re
import secrets
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import webbrowser
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional


ROOT = Path(__file__).resolve().parent
CONFIG_PATH = ROOT / "config" / "gmail_accounts.json"
CONFIG_EXAMPLE_PATH = ROOT / "config" / "gmail_accounts.example.json"
TOKEN_DIR = ROOT / ".tokens"
OUTPUT_DIR = ROOT / "outputs"
GMAIL_BASE = "https://gmail.googleapis.com/gmail/v1"
SCOPE = "https://www.googleapis.com/auth/gmail.readonly"


class ConnectorError(RuntimeError):
    pass


class OAuthCallbackHandler(BaseHTTPRequestHandler):
    server_version = "GmailOAuthCallback/1.0"
    code: Optional[str] = None
    state: Optional[str] = None
    error: Optional[str] = None

    def do_GET(self) -> None:
        parsed = urllib.parse.urlparse(self.path)
        query = urllib.parse.parse_qs(parsed.query)
        type(self).code = query.get("code", [None])[0]
        type(self).state = query.get("state", [None])[0]
        type(self).error = query.get("error", [None])[0]
        (OUTPUT_DIR / "gmail_oauth_callback.log").write_text(
            json.dumps(
                {
                    "path": self.path,
                    "code_present": bool(type(self).code),
                    "state_present": bool(type(self).state),
                    "error": type(self).error,
                },
                indent=2,
                ensure_ascii=True,
            )
            + "\n",
            encoding="utf-8",
        )

        body = (
            "<html><body style='font-family:system-ui;background:#0d0f0e;color:#f1f4ef;"
            "padding:40px'><h1>Gmail connected</h1>"
            "<p>You can return to the terminal.</p></body></html>"
        ).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, fmt: str, *args: Any) -> None:
        return


def read_json(path: Path) -> Dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, ensure_ascii=True) + "\n", encoding="utf-8")


def load_config(path: Path = CONFIG_PATH) -> Dict[str, Any]:
    if not path.exists():
        raise ConnectorError(
            f"Missing {path}. Copy {CONFIG_EXAMPLE_PATH.name} to {path.name} "
            "and add your downloaded Google OAuth credentials JSON path."
        )

    config = read_json(path)
    accounts = config.get("accounts", [])
    if not isinstance(accounts, list) or not accounts:
        raise ConnectorError("Config must include at least one Gmail account.")

    for account in accounts:
        credentials_path = ROOT / str(account.get("credentials_path", ""))
        if not credentials_path.exists():
            raise ConnectorError(
                f"Credentials file not found for {account.get('name', '(unnamed)')}: {credentials_path}"
            )
    return config


def safe_slug(value: str) -> str:
    slug = re.sub(r"[^a-zA-Z0-9_.-]+", "_", value.strip())
    return slug.strip("._") or "account"


def token_path(account: Dict[str, Any]) -> Path:
    return TOKEN_DIR / f"gmail_{safe_slug(str(account['name']))}.json"


def client_config(account: Dict[str, Any]) -> Dict[str, Any]:
    path = ROOT / str(account["credentials_path"])
    raw = read_json(path)
    if "installed" in raw:
        return raw["installed"]
    if "web" in raw:
        return raw["web"]
    raise ConnectorError(f"Unsupported Google credentials JSON shape: {path}")


def http_json(
    url: str,
    method: str = "GET",
    headers: Optional[Dict[str, str]] = None,
    data: Optional[bytes] = None,
) -> Dict[str, Any]:
    request = urllib.request.Request(url=url, data=data, method=method)
    request.add_header("Accept", "application/json")
    for key, value in (headers or {}).items():
        request.add_header(key, value)

    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            body = response.read().decode("utf-8")
            return json.loads(body) if body else {}
    except urllib.error.HTTPError as error:
        raw = error.read().decode("utf-8", errors="replace")
        try:
            payload = json.loads(raw)
        except json.JSONDecodeError:
            payload = {"error": raw}
        message = payload.get("error_description") or payload.get("error", {}).get("message") or str(payload)
        raise ConnectorError(message) from error
    except urllib.error.URLError as error:
        raise ConnectorError(f"Network error: {error.reason}") from error


def post_form(url: str, form: Dict[str, str]) -> Dict[str, Any]:
    encoded = urllib.parse.urlencode(form).encode("utf-8")
    return http_json(
        url,
        method="POST",
        headers={"Content-Type": "application/x-www-form-urlencoded"},
        data=encoded,
    )


def is_token_valid(token: Dict[str, Any]) -> bool:
    return int(token.get("expires_at", 0)) > int(time.time()) + 120


def load_token(account: Dict[str, Any]) -> Dict[str, Any]:
    path = token_path(account)
    if not path.exists():
        return {}
    return read_json(path)


def save_token(account: Dict[str, Any], token: Dict[str, Any]) -> None:
    existing = load_token(account)
    if "refresh_token" not in token and existing.get("refresh_token"):
        token["refresh_token"] = existing["refresh_token"]
    token["expires_at"] = int(time.time()) + int(token.get("expires_in", 3600))
    token["account_name"] = account["name"]
    write_json(token_path(account), token)


def pkce_pair() -> tuple[str, str]:
    verifier = secrets.token_urlsafe(64)
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    challenge = base64.urlsafe_b64encode(digest).decode("ascii").rstrip("=")
    return verifier, challenge


def refresh_access_token(account: Dict[str, Any], token: Dict[str, Any]) -> Dict[str, Any]:
    client = client_config(account)
    refresh_token = token.get("refresh_token")
    if not refresh_token:
        return {}

    form = {
        "client_id": str(client["client_id"]),
        "grant_type": "refresh_token",
        "refresh_token": str(refresh_token),
    }
    if client.get("client_secret"):
        form["client_secret"] = str(client["client_secret"])

    refreshed = post_form(str(client.get("token_uri") or "https://oauth2.googleapis.com/token"), form)
    save_token(account, refreshed)
    return refreshed


def authenticate_account(account: Dict[str, Any], force: bool = False) -> Dict[str, Any]:
    token = load_token(account)
    if token and is_token_valid(token) and not force:
        return token

    if token and token.get("refresh_token") and not force:
        try:
            return refresh_access_token(account, token)
        except ConnectorError:
            pass

    return run_installed_app_flow(account)


def run_installed_app_flow(account: Dict[str, Any]) -> Dict[str, Any]:
    client = client_config(account)
    verifier, challenge = pkce_pair()
    state = secrets.token_urlsafe(24)

    OAuthCallbackHandler.code = None
    OAuthCallbackHandler.state = None
    OAuthCallbackHandler.error = None

    server = ThreadingHTTPServer(("localhost", 0), OAuthCallbackHandler)
    redirect_uri = f"http://localhost:{server.server_port}/"

    auth_params = {
        "client_id": str(client["client_id"]),
        "redirect_uri": redirect_uri,
        "response_type": "code",
        "scope": SCOPE,
        "access_type": "offline",
        "prompt": "consent",
        "state": state,
        "code_challenge": challenge,
        "code_challenge_method": "S256",
    }
    auth_uri = str(client.get("auth_uri") or "https://accounts.google.com/o/oauth2/v2/auth")
    auth_url = f"{auth_uri}?{urllib.parse.urlencode(auth_params)}"
    auth_url_path = OUTPUT_DIR / f"gmail_auth_url_{safe_slug(str(account['name']))}.txt"
    auth_url_path.parent.mkdir(parents=True, exist_ok=True)
    auth_url_path.write_text(auth_url + "\n", encoding="utf-8")

    print(f"\nSign in for Gmail account: {account['name']}")
    print("Open this URL in your browser:")
    print(auth_url)
    print(f"\nSaved auth URL to {auth_url_path}")
    try:
        opened = webbrowser.open(auth_url)
    except Exception:
        opened = False
    if opened:
        print("Opened your default browser for Google sign-in.")
    else:
        print("Browser did not open automatically; paste the saved URL into your browser.")
    print("\nWaiting for Google sign-in callback...")

    deadline = time.time() + 300
    while time.time() < deadline and not OAuthCallbackHandler.code and not OAuthCallbackHandler.error:
        server.handle_request()
    server.server_close()

    if OAuthCallbackHandler.error:
        raise ConnectorError(f"Google sign-in failed: {OAuthCallbackHandler.error}")
    if not OAuthCallbackHandler.code:
        raise ConnectorError("Timed out waiting for Google sign-in.")
    if OAuthCallbackHandler.state != state:
        raise ConnectorError("OAuth state mismatch.")

    form = {
        "client_id": str(client["client_id"]),
        "code": OAuthCallbackHandler.code,
        "code_verifier": verifier,
        "grant_type": "authorization_code",
        "redirect_uri": redirect_uri,
    }
    if client.get("client_secret"):
        form["client_secret"] = str(client["client_secret"])

    token = post_form(str(client.get("token_uri") or "https://oauth2.googleapis.com/token"), form)
    save_token(account, token)
    print(f"Authenticated {account['name']}.")
    return token


def gmail_get(url: str, access_token: str) -> Dict[str, Any]:
    return http_json(url, headers={"Authorization": f"Bearer {access_token}"})


def fetch_profile(access_token: str) -> Dict[str, Any]:
    return gmail_get(f"{GMAIL_BASE}/users/me/profile", access_token)


def fetch_message_ids(account: Dict[str, Any], access_token: str) -> List[str]:
    max_messages = int(account.get("max_messages") or 50)
    params = {
        "maxResults": str(min(max_messages, 100)),
        "q": str(account.get("query") or "in:inbox newer_than:30d"),
    }
    url = f"{GMAIL_BASE}/users/me/messages?{urllib.parse.urlencode(params)}"
    ids: List[str] = []

    while url and len(ids) < max_messages:
        page = gmail_get(url, access_token)
        messages = page.get("messages", [])
        if not isinstance(messages, list):
            raise ConnectorError("Unexpected message list response from Gmail.")
        ids.extend(str(message["id"]) for message in messages if message.get("id"))
        token = page.get("nextPageToken")
        if token and len(ids) < max_messages:
            next_params = {**params, "pageToken": token}
            url = f"{GMAIL_BASE}/users/me/messages?{urllib.parse.urlencode(next_params)}"
        else:
            url = ""
    return ids[:max_messages]


def fetch_message(message_id: str, access_token: str) -> Dict[str, Any]:
    params = urllib.parse.urlencode({"format": "full"})
    return gmail_get(f"{GMAIL_BASE}/users/me/messages/{message_id}?{params}", access_token)


def header_value(message: Dict[str, Any], name: str) -> str:
    headers = message.get("payload", {}).get("headers", [])
    for header in headers:
        if str(header.get("name", "")).lower() == name.lower():
            return str(header.get("value") or "")
    return ""


def decode_gmail_data(value: str) -> str:
    if not value:
        return ""
    padded = value + "=" * (-len(value) % 4)
    decoded = base64.urlsafe_b64decode(padded.encode("ascii"))
    return decoded.decode("utf-8", errors="replace")


def extract_body_from_part(part: Dict[str, Any], preferred_mime: str) -> str:
    mime_type = str(part.get("mimeType") or "")
    body = part.get("body") if isinstance(part.get("body"), dict) else {}
    if mime_type == preferred_mime and body.get("data"):
        return decode_gmail_data(str(body["data"]))

    for child in part.get("parts", []) or []:
        found = extract_body_from_part(child, preferred_mime)
        if found:
            return found
    return ""


def html_to_text(value: str) -> str:
    text = re.sub(r"(?is)<(script|style).*?</\1>", " ", value)
    text = re.sub(r"(?i)<br\s*/?>", "\n", text)
    text = re.sub(r"(?i)</p>", "\n\n", text)
    text = re.sub(r"<[^>]+>", " ", text)
    return html.unescape(text)


def clean_body(value: str) -> str:
    text = value.replace("\r\n", "\n").replace("\r", "\n")
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def extract_body(message: Dict[str, Any]) -> str:
    payload = message.get("payload", {})
    plain = extract_body_from_part(payload, "text/plain")
    if plain:
        return clean_body(plain)

    html_body = extract_body_from_part(payload, "text/html")
    if html_body:
        return clean_body(html_to_text(html_body))

    snippet = str(message.get("snippet") or "")
    return clean_body(html.unescape(snippet))


def timestamp_from_gmail(message: Dict[str, Any]) -> str:
    internal = message.get("internalDate")
    if internal:
        try:
            seconds = int(internal) / 1000
            return datetime.fromtimestamp(seconds, timezone.utc).isoformat()
        except (TypeError, ValueError):
            pass
    return header_value(message, "Date")


def normalize_message(account: Dict[str, Any], profile: Dict[str, Any], message: Dict[str, Any]) -> Dict[str, Any]:
    account_slug = safe_slug(str(account["name"]))
    message_id = str(message.get("id") or "message")
    body = extract_body(message)
    return {
        "id": f"gmail-{account_slug}-{safe_slug(message_id)}",
        "sender": header_value(message, "From") or "Unknown Sender",
        "timestamp": timestamp_from_gmail(message),
        "subject": header_value(message, "Subject") or "(no subject)",
        "body": body,
        "full_body": body,
        "source_account": str(profile.get("emailAddress") or account["name"]),
        "thread_id": str(message.get("threadId") or ""),
    }


def sync_accounts(config: Dict[str, Any], account_names: Optional[Iterable[str]] = None) -> List[Dict[str, Any]]:
    wanted = {name.lower() for name in account_names or []}
    output: List[Dict[str, Any]] = []

    for account in config["accounts"]:
        name = str(account["name"])
        if wanted and name.lower() not in wanted:
            continue

        token = authenticate_account(account)
        access_token = str(token["access_token"])
        profile = fetch_profile(access_token)
        ids = fetch_message_ids(account, access_token)
        messages = [fetch_message(message_id, access_token) for message_id in ids]
        normalized = [normalize_message(account, profile, message) for message in messages]
        output.extend(normalized)
        print(f"Fetched {len(normalized)} messages from {name}.")

    output.sort(key=lambda email: email.get("timestamp", ""), reverse=True)
    return output


def copy_example_config() -> None:
    if CONFIG_PATH.exists():
        print(f"Config already exists: {CONFIG_PATH}")
        return
    CONFIG_PATH.write_text(CONFIG_EXAMPLE_PATH.read_text(encoding="utf-8"), encoding="utf-8")
    print(f"Created {CONFIG_PATH}")
    print("Add your Google OAuth credentials JSON path before authenticating.")


def cmd_init(_: argparse.Namespace) -> None:
    copy_example_config()


def cmd_auth(args: argparse.Namespace) -> None:
    config = load_config(args.config)
    wanted = {name.lower() for name in args.account or []}
    for account in config["accounts"]:
        if wanted and str(account["name"]).lower() not in wanted:
            continue
        authenticate_account(account, force=args.force)


def cmd_sync(args: argparse.Namespace) -> None:
    config = load_config(args.config)
    emails = sync_accounts(config, args.account)
    output_path = (ROOT / str(config.get("output_path") or "data/gmail_emails.json")).resolve()
    write_json(output_path, emails)
    print(f"Saved {len(emails)} Gmail emails to {output_path}")


def cmd_status(args: argparse.Namespace) -> None:
    config = load_config(args.config)
    for account in config["accounts"]:
        token = load_token(account)
        status = "authenticated" if token and is_token_valid(token) else "needs sign-in"
        if token and not is_token_valid(token) and token.get("refresh_token"):
            status = "refreshable"
        print(f"{account['name']}: {status}")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Sync Gmail into the triage dashboard")
    parser.add_argument("--config", type=Path, default=CONFIG_PATH)
    subparsers = parser.add_subparsers(dest="command", required=True)

    init = subparsers.add_parser("init", help="create config/gmail_accounts.json from the example")
    init.set_defaults(func=cmd_init)

    auth = subparsers.add_parser("auth", help="authenticate Gmail accounts")
    auth.add_argument("--account", action="append", help="account name from config; repeat for multiple")
    auth.add_argument("--force", action="store_true", help="force a new sign-in")
    auth.set_defaults(func=cmd_auth)

    sync = subparsers.add_parser("sync", help="fetch Gmail inbox messages into data/gmail_emails.json")
    sync.add_argument("--account", action="append", help="account name from config; repeat for multiple")
    sync.set_defaults(func=cmd_sync)

    status = subparsers.add_parser("status", help="show local auth-token status")
    status.set_defaults(func=cmd_status)

    return parser


def main() -> None:
    parser = build_parser()
    args = parser.parse_args()
    try:
        args.func(args)
    except ConnectorError as error:
        print(f"Gmail connector error: {error}", file=sys.stderr)
        raise SystemExit(1) from error


if __name__ == "__main__":
    main()
