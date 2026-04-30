#!/usr/bin/env python3
"""Read-only Outlook/Microsoft 365 sync for the email triage dashboard.

This uses Microsoft Graph with the OAuth device-code flow and only standard
Python libraries. Tokens are stored locally in .tokens/ and are not needed by
the dashboard once messages are exported.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional

from email_triage_assistant import load_emails


ROOT = Path(__file__).resolve().parent
CONFIG_PATH = ROOT / "config" / "outlook_accounts.json"
CONFIG_EXAMPLE_PATH = ROOT / "config" / "outlook_accounts.example.json"
TOKEN_DIR = ROOT / ".tokens"
SAMPLE_DATA_PATH = ROOT / "data" / "emails.json"
GRAPH_BASE = "https://graph.microsoft.com/v1.0"
SCOPES = [
    "offline_access",
    "https://graph.microsoft.com/User.Read",
    "https://graph.microsoft.com/Mail.Read",
]


class ConnectorError(RuntimeError):
    pass


def read_json(path: Path) -> Dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, ensure_ascii=True) + "\n", encoding="utf-8")


def load_config(path: Path = CONFIG_PATH) -> Dict[str, Any]:
    if not path.exists():
        raise ConnectorError(
            f"Missing {path}. Copy {CONFIG_EXAMPLE_PATH.name} to {path.name} "
            "and add your Microsoft Application (client) ID."
        )

    config = read_json(path)
    accounts = config.get("accounts", [])
    if not isinstance(accounts, list) or not accounts:
        raise ConnectorError("Config must include at least one account.")

    for account in accounts:
        if "PASTE_APPLICATION_CLIENT_ID_HERE" in str(account.get("client_id", "")):
            raise ConnectorError(
                f"Account {account.get('name', '(unnamed)')} still has the placeholder client_id."
            )
    return config


def token_path(account: Dict[str, Any]) -> Path:
    account_name = safe_slug(str(account["name"]))
    return TOKEN_DIR / f"outlook_{account_name}.json"


def safe_slug(value: str) -> str:
    slug = re.sub(r"[^a-zA-Z0-9_.-]+", "_", value.strip())
    return slug.strip("._") or "account"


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


def tenant_for(account: Dict[str, Any]) -> str:
    return str(account.get("tenant") or "common").strip()


def token_endpoint(account: Dict[str, Any]) -> str:
    return f"https://login.microsoftonline.com/{tenant_for(account)}/oauth2/v2.0/token"


def device_endpoint(account: Dict[str, Any]) -> str:
    return f"https://login.microsoftonline.com/{tenant_for(account)}/oauth2/v2.0/devicecode"


def is_token_valid(token: Dict[str, Any]) -> bool:
    return int(token.get("expires_at", 0)) > int(time.time()) + 120


def load_token(account: Dict[str, Any]) -> Dict[str, Any]:
    path = token_path(account)
    if not path.exists():
        return {}
    return read_json(path)


def save_token(account: Dict[str, Any], token: Dict[str, Any]) -> None:
    token["expires_at"] = int(time.time()) + int(token.get("expires_in", 3600))
    token["account_name"] = account["name"]
    token["tenant"] = tenant_for(account)
    token_path(account).parent.mkdir(parents=True, exist_ok=True)
    write_json(token_path(account), token)


def refresh_access_token(account: Dict[str, Any], token: Dict[str, Any]) -> Dict[str, Any]:
    refresh_token = token.get("refresh_token")
    if not refresh_token:
        return {}

    refreshed = post_form(
        token_endpoint(account),
        {
            "client_id": str(account["client_id"]),
            "grant_type": "refresh_token",
            "refresh_token": str(refresh_token),
            "scope": " ".join(SCOPES),
        },
    )
    save_token(account, refreshed)
    return refreshed


def start_device_flow(account: Dict[str, Any]) -> Dict[str, Any]:
    return post_form(
        device_endpoint(account),
        {
            "client_id": str(account["client_id"]),
            "scope": " ".join(SCOPES),
        },
    )


def poll_device_flow(account: Dict[str, Any], device: Dict[str, Any]) -> Dict[str, Any]:
    expires_at = int(time.time()) + int(device.get("expires_in", 900))
    interval = int(device.get("interval", 5))

    while int(time.time()) < expires_at:
        time.sleep(interval)
        try:
            token = post_form(
                token_endpoint(account),
                {
                    "client_id": str(account["client_id"]),
                    "grant_type": "urn:ietf:params:oauth:grant-type:device_code",
                    "device_code": str(device["device_code"]),
                },
            )
            save_token(account, token)
            return token
        except ConnectorError as error:
            text = str(error)
            if "authorization_pending" in text:
                continue
            if "slow_down" in text:
                interval += 5
                continue
            raise

    raise ConnectorError("Device sign-in expired. Run auth again.")


def authenticate_account(account: Dict[str, Any], force: bool = False) -> Dict[str, Any]:
    token = load_token(account)
    if token and is_token_valid(token) and not force:
        return token

    if token and token.get("refresh_token") and not force:
        try:
            return refresh_access_token(account, token)
        except ConnectorError:
            pass

    device = start_device_flow(account)
    print(f"\nSign in for account: {account['name']}")
    print(device.get("message") or f"Go to {device.get('verification_uri')} and enter {device.get('user_code')}.")
    print("Waiting for Microsoft sign-in...")
    token = poll_device_flow(account, device)
    print(f"Authenticated {account['name']}.")
    return token


def graph_get(url: str, access_token: str) -> Dict[str, Any]:
    return http_json(
        url,
        headers={
            "Authorization": f"Bearer {access_token}",
            "Prefer": 'outlook.body-content-type="text"',
        },
    )


def fetch_profile(access_token: str) -> Dict[str, Any]:
    return graph_get(f"{GRAPH_BASE}/me?$select=displayName,mail,userPrincipalName", access_token)


def fetch_messages(account: Dict[str, Any], access_token: str) -> List[Dict[str, Any]]:
    folder = urllib.parse.quote(str(account.get("mail_folder") or "inbox"))
    max_messages = int(account.get("max_messages") or 50)
    select = "id,receivedDateTime,from,sender,subject,bodyPreview,body,conversationId"
    params = urllib.parse.urlencode(
        {
            "$top": min(max_messages, 100),
            "$select": select,
            "$orderby": "receivedDateTime desc",
        }
    )
    url = f"{GRAPH_BASE}/me/mailFolders/{folder}/messages?{params}"

    messages: List[Dict[str, Any]] = []
    while url and len(messages) < max_messages:
        page = graph_get(url, access_token)
        values = page.get("value", [])
        if not isinstance(values, list):
            raise ConnectorError("Unexpected messages response from Microsoft Graph.")
        messages.extend(values)
        url = page.get("@odata.nextLink")
    return messages[:max_messages]


def sender_from_graph(message: Dict[str, Any]) -> str:
    source = message.get("from") or message.get("sender") or {}
    email = source.get("emailAddress", {}) if isinstance(source, dict) else {}
    name = str(email.get("name") or "").strip()
    address = str(email.get("address") or "").strip()
    if name and address:
        return f"{name} <{address}>"
    return address or name or "Unknown Sender"


def body_from_graph(message: Dict[str, Any]) -> str:
    body = message.get("body") if isinstance(message.get("body"), dict) else {}
    content = str(body.get("content") or "").strip()
    if content:
        return clean_body(content)
    return clean_body(str(message.get("bodyPreview") or ""))


def clean_body(value: str) -> str:
    text = value.replace("\r\n", "\n").replace("\r", "\n")
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def timestamp_from_graph(message: Dict[str, Any]) -> str:
    value = str(message.get("receivedDateTime") or "")
    if value:
        return value
    date_header = str(message.get("sentDateTime") or "")
    if date_header:
        try:
            return parsedate_to_datetime(date_header).isoformat()
        except (TypeError, ValueError):
            return date_header
    return ""


def normalize_message(account: Dict[str, Any], profile: Dict[str, Any], message: Dict[str, Any]) -> Dict[str, Any]:
    account_slug = safe_slug(str(account["name"]))
    raw_id = safe_slug(str(message.get("id") or "message"))
    mailbox = profile.get("mail") or profile.get("userPrincipalName") or account["name"]
    body = body_from_graph(message)
    return {
        "id": f"outlook-{account_slug}-{raw_id}",
        "sender": sender_from_graph(message),
        "timestamp": timestamp_from_graph(message),
        "subject": str(message.get("subject") or "(no subject)"),
        "body": body,
        "full_body": body,
        "source_account": str(mailbox),
        "thread_id": str(message.get("conversationId") or ""),
    }


def sync_accounts(config: Dict[str, Any], account_names: Optional[Iterable[str]] = None) -> List[Dict[str, Any]]:
    wanted = {name.lower() for name in account_names or []}
    output: List[Dict[str, Any]] = []

    if config.get("include_sample_data"):
        output.extend(load_emails(SAMPLE_DATA_PATH))

    for account in config["accounts"]:
        name = str(account["name"])
        if wanted and name.lower() not in wanted:
            continue

        token = authenticate_account(account)
        access_token = str(token["access_token"])
        profile = fetch_profile(access_token)
        messages = fetch_messages(account, access_token)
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
    print("Edit it and replace PASTE_APPLICATION_CLIENT_ID_HERE.")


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
    output_path = (ROOT / str(config.get("output_path") or "data/outlook_emails.json")).resolve()
    write_json(output_path, emails)
    print(f"Saved {len(emails)} Outlook emails to {output_path}")


def cmd_status(args: argparse.Namespace) -> None:
    config = load_config(args.config)
    for account in config["accounts"]:
        token = load_token(account)
        status = "authenticated" if token and is_token_valid(token) else "needs sign-in"
        if token and not is_token_valid(token) and token.get("refresh_token"):
            status = "refreshable"
        print(f"{account['name']}: {status}")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Sync Outlook mail into the triage dashboard")
    parser.add_argument("--config", type=Path, default=CONFIG_PATH)
    subparsers = parser.add_subparsers(dest="command", required=True)

    init = subparsers.add_parser("init", help="create config/outlook_accounts.json from the example")
    init.set_defaults(func=cmd_init)

    auth = subparsers.add_parser("auth", help="authenticate Outlook accounts")
    auth.add_argument("--account", action="append", help="account name from config; repeat for multiple")
    auth.add_argument("--force", action="store_true", help="force a new sign-in")
    auth.set_defaults(func=cmd_auth)

    sync = subparsers.add_parser("sync", help="fetch Outlook inbox messages into data/outlook_emails.json")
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
        print(f"Outlook connector error: {error}", file=sys.stderr)
        raise SystemExit(1) from error


if __name__ == "__main__":
    main()
