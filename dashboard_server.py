#!/usr/bin/env python3
"""Local dashboard server for the email triage MVP."""

from __future__ import annotations

import json
import mimetypes
from datetime import datetime, timezone
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Dict, List
from urllib.parse import parse_qs, urlparse

from email_triage_assistant import (
    load_emails,
    retrieve_sender_emails,
    summarize_sender_context,
    triage_email,
    write_json,
)


ROOT = Path(__file__).resolve().parent
DATA_PATH = ROOT / "data" / "emails.json"
OUTLOOK_DATA_PATH = ROOT / "data" / "outlook_emails.json"
GMAIL_DATA_PATH = ROOT / "data" / "gmail_emails.json"
STATE_PATH = ROOT / "data" / "email_state.json"
WEEKLY_REPORTS_PATH = ROOT / "data" / "weekly_reports.json"
DASHBOARD_DIR = ROOT / "dashboard"
SYNC_WINDOW_DAYS = 30

SOURCE_CONFIGS: Dict[str, Dict[str, Any]] = {
    "gmail": {
        "id": "gmail",
        "name": "Gmail",
        "label": "Gmail sync",
        "path": GMAIL_DATA_PATH,
        "history_label": f"Last {SYNC_WINDOW_DAYS} days",
    },
    "outlook": {
        "id": "outlook",
        "name": "Outlook",
        "label": "Outlook sync",
        "path": OUTLOOK_DATA_PATH,
        "history_label": f"Last {SYNC_WINDOW_DAYS} days",
    },
    "sample": {
        "id": "sample",
        "name": "Sample",
        "label": "Sample data",
        "path": DATA_PATH,
        "history_label": "Demo dataset",
    },
}

TRIAGE_SNAPSHOT_KEYS = (
    "priority",
    "summary",
    "recommended_action",
    "follow_up_required",
    "category",
)


def history_label_for_source(source_id: str) -> str:
    config = SOURCE_CONFIGS[source_id]
    path = config["path"]
    if not path.exists():
        return config["history_label"]

    try:
        emails = load_emails(path)
    except Exception:
        return config["history_label"]

    timestamps = sorted(email.get("timestamp", "")[:10] for email in emails if email.get("timestamp"))
    if not timestamps:
        return config["history_label"]
    if timestamps[0] == timestamps[-1]:
        return timestamps[0]
    return f"{timestamps[0]} to {timestamps[-1]}"


def source_metadata(source_id: str) -> Dict[str, Any]:
    config = SOURCE_CONFIGS[source_id]
    path = config["path"]
    return {
        "id": config["id"],
        "name": config["name"],
        "label": config["label"],
        "path": str(path.relative_to(ROOT)),
        "history_label": history_label_for_source(source_id),
        "updated_at": datetime.fromtimestamp(path.stat().st_mtime, tz=timezone.utc).isoformat()
        if path.exists()
        else None,
    }


def available_sources() -> List[Dict[str, Any]]:
    live_sources = []
    for source_id in ("gmail", "outlook"):
        path = SOURCE_CONFIGS[source_id]["path"]
        if path.exists() and path.stat().st_size > 2:
            live_sources.append(source_metadata(source_id))
    return live_sources or [source_metadata("sample")]


def resolve_source_id(requested: str | None) -> str:
    sources = available_sources()
    available_ids = {source["id"] for source in sources}
    if requested in available_ids:
        return str(requested)
    return sources[0]["id"]


def load_source_emails(source_id: str) -> List[Dict[str, Any]]:
    resolved_source = resolve_source_id(source_id)
    return load_emails(SOURCE_CONFIGS[resolved_source]["path"])


def load_email_state() -> Dict[str, Dict[str, Any]]:
    if not STATE_PATH.exists():
        return {}
    try:
        data = json.loads(STATE_PATH.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return {}
    return data if isinstance(data, dict) else {}


def save_email_state(state: Dict[str, Dict[str, Any]]) -> None:
    write_json(STATE_PATH, state)


def load_weekly_reports() -> List[Dict[str, Any]]:
    if not WEEKLY_REPORTS_PATH.exists():
        return []

    try:
        payload = json.loads(WEEKLY_REPORTS_PATH.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return []

    raw_reports = payload.get("reports", []) if isinstance(payload, dict) else payload
    if not isinstance(raw_reports, list):
        return []

    reports: List[Dict[str, Any]] = []
    for index, raw_report in enumerate(raw_reports, start=1):
        if not isinstance(raw_report, dict):
            continue
        report = normalize_weekly_report(raw_report, fallback_id=f"weekly-report-{index}")
        if report:
            reports.append(report)

    reports.sort(
        key=lambda report: (
            report.get("week_start", ""),
            report.get("generated_at", ""),
            report.get("id", ""),
        ),
        reverse=True,
    )
    return reports


def normalize_weekly_report_item(raw_item: Any) -> Dict[str, str] | None:
    if isinstance(raw_item, str):
        note = raw_item.strip()
        if not note:
            return None
        return {"sender": "", "subject": "", "date": "", "note": note}

    if not isinstance(raw_item, dict):
        return None

    sender = str(raw_item.get("sender", "")).strip()
    subject = str(raw_item.get("subject", "")).strip()
    date = str(raw_item.get("date", "")).strip()
    note = str(
        raw_item.get("note")
        or raw_item.get("summary")
        or raw_item.get("description")
        or raw_item.get("task")
        or ""
    ).strip()

    if not any((sender, subject, date, note)):
        return None

    return {
        "sender": sender,
        "subject": subject,
        "date": date,
        "note": note,
    }


def normalize_weekly_report_items(raw_items: Any) -> List[Dict[str, str]]:
    if not isinstance(raw_items, list):
        return []

    items: List[Dict[str, str]] = []
    for raw_item in raw_items:
        item = normalize_weekly_report_item(raw_item)
        if item:
            items.append(item)
    return items


def normalize_weekly_report(raw_report: Dict[str, Any], fallback_id: str) -> Dict[str, Any]:
    week_start = str(raw_report.get("week_start", "")).strip()
    week_end = str(raw_report.get("week_end", "")).strip()
    title = str(raw_report.get("title", "")).strip()
    if not title:
        if week_start and week_end:
            title = f"Week of {week_start} to {week_end}"
        elif week_start:
            title = f"Week of {week_start}"
        else:
            title = "Weekly Report"

    highlights = normalize_weekly_report_items(raw_report.get("highlights"))
    weekend_notes = normalize_weekly_report_items(raw_report.get("weekend_notes"))
    follow_ups = normalize_weekly_report_items(raw_report.get("follow_ups"))
    suggested_tasks = normalize_weekly_report_items(raw_report.get("suggested_tasks"))

    return {
        "id": str(raw_report.get("id") or fallback_id),
        "type": str(raw_report.get("type") or "weekly_recap"),
        "title": title,
        "week_start": week_start,
        "week_end": week_end,
        "generated_at": str(raw_report.get("generated_at", "")).strip(),
        "summary": str(raw_report.get("summary", "")).strip(),
        "highlights": highlights,
        "weekend_notes": weekend_notes,
        "follow_ups": follow_ups,
        "suggested_tasks": suggested_tasks,
        "counts": {
            "highlights": len(highlights),
            "weekend_notes": len(weekend_notes),
            "follow_ups": len(follow_ups),
            "suggested_tasks": len(suggested_tasks),
        },
    }


def weekly_report_stats(reports: List[Dict[str, Any]]) -> Dict[str, Any]:
    latest = reports[0] if reports else None
    oldest = reports[-1] if reports else None

    return {
        "total_reports": len(reports),
        "total_highlights": sum(report["counts"]["highlights"] for report in reports),
        "total_follow_ups": sum(report["counts"]["follow_ups"] for report in reports),
        "total_tasks": sum(report["counts"]["suggested_tasks"] for report in reports),
        "latest_week": latest["title"] if latest else "",
        "latest_generated_at": latest["generated_at"] if latest else "",
        "coverage_start": oldest["week_start"] if oldest else "",
        "coverage_end": latest["week_end"] if latest else "",
    }


def state_key(source_id: str, email_id: str) -> str:
    return f"{source_id}:{email_id}"


def persist_email_state(
    email_state: Dict[str, Dict[str, Any]],
    key: str,
    stored_state: Dict[str, Any],
) -> None:
    if stored_state:
        email_state[key] = stored_state
    else:
        email_state.pop(key, None)


def frozen_triage_snapshot(triage: Dict[str, Any]) -> Dict[str, Any]:
    return {key: triage[key] for key in TRIAGE_SNAPSHOT_KEYS if key in triage}


def build_frozen_triage(
    email: Dict[str, Any],
    source_id: str,
    email_state: Dict[str, Dict[str, Any]],
) -> tuple[Dict[str, Any], bool]:
    key = state_key(source_id, email["id"])
    stored_state = email_state.get(key, {})
    snapshot = stored_state.get("triage_snapshot")

    if not isinstance(snapshot, dict) or any(field not in snapshot for field in TRIAGE_SNAPSHOT_KEYS):
        live_triage = triage_email(email)
        snapshot = frozen_triage_snapshot(live_triage)
        stored_state = dict(stored_state)
        stored_state["triage_snapshot"] = snapshot
        persist_email_state(email_state, key, stored_state)
        changed = True
    else:
        changed = False

    return {
        "email_id": email["id"],
        "sender": email["sender"],
        "timestamp": email["timestamp"],
        "subject": email["subject"],
        "priority": snapshot["priority"],
        "summary": snapshot["summary"],
        "recommended_action": snapshot["recommended_action"],
        "follow_up_required": bool(snapshot["follow_up_required"]),
        "category": snapshot["category"],
    }, changed


def apply_resolution_state(
    email: Dict[str, Any],
    triage: Dict[str, Any],
    source_id: str,
    email_state: Dict[str, Dict[str, Any]],
) -> Dict[str, Any]:
    stored_state = email_state.get(state_key(source_id, email["id"]), {})
    resolved = bool(stored_state.get("resolved"))
    seen = bool(stored_state.get("seen"))
    triage_payload = dict(triage)
    triage_payload["suggested_priority"] = triage.get("priority")
    triage_payload["suggested_follow_up_required"] = bool(triage.get("follow_up_required"))
    if "priority_override" in stored_state:
        triage_payload["priority"] = stored_state.get("priority_override")
        triage_payload["priority_selection"] = stored_state.get("priority_override") or "none"
        triage_payload["priority_overridden"] = True
    else:
        triage_payload["priority_selection"] = "auto"
    triage_payload["priority_overridden"] = False
    if "follow_up_override" in stored_state:
        triage_payload["follow_up_required"] = bool(stored_state.get("follow_up_override"))
        triage_payload["follow_up_overridden"] = True
    else:
        triage_payload["follow_up_overridden"] = False

    if resolved and not seen:
        seen = True

    triage_payload["resolved"] = resolved
    triage_payload["resolved_at"] = stored_state.get("resolved_at")
    triage_payload["seen"] = seen
    triage_payload["seen_at"] = stored_state.get("seen_at")
    triage_payload["is_new"] = not seen and not resolved
    triage_payload["status"] = "Resolved" if resolved else ("Follow-up" if triage_payload["follow_up_required"] else "Open")

    if resolved:
        triage_payload["follow_up_required"] = False

    return {**email, "triage": triage_payload}


def load_triaged_emails(source_id: str) -> List[Dict[str, Any]]:
    emails = load_source_emails(source_id)
    email_state = load_email_state()
    results = []
    state_changed = False
    for email in sorted(emails, key=lambda item: item.get("timestamp", ""), reverse=True):
        triage, triage_changed = build_frozen_triage(email, source_id, email_state)
        state_changed = state_changed or triage_changed
        results.append(apply_resolution_state(email, triage, source_id, email_state))
    if state_changed:
        save_email_state(email_state)
    return results


def dashboard_stats(items: List[Dict[str, Any]]) -> Dict[str, Any]:
    priorities = {"High": 0, "Medium": 0, "Low": 0}
    no_status = 0
    follow_up = 0
    resolved = 0
    new_count = 0
    senders = set()

    for item in items:
        priority = item["triage"].get("priority")
        if priority in priorities:
            priorities[priority] = priorities.get(priority, 0) + 1
        else:
            no_status += 1
        if item["triage"]["follow_up_required"]:
            follow_up += 1
        if item["triage"].get("resolved"):
            resolved += 1
        if item["triage"].get("is_new"):
            new_count += 1
        senders.add(item["sender"])

    return {
        "total": len(items),
        "priorities": priorities,
        "no_status": no_status,
        "follow_up_required": follow_up,
        "resolved": resolved,
        "new_count": new_count,
        "sender_count": len(senders),
    }


class DashboardHandler(BaseHTTPRequestHandler):
    server_version = "EmailTriageDashboard/1.0"

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        path = parsed.path
        params = parse_qs(parsed.query)

        if path == "/":
            self.serve_file(DASHBOARD_DIR / "index.html")
            return

        if path == "/api/emails":
            source_id = resolve_source_id(params.get("source", [None])[0])
            items = load_triaged_emails(source_id)
            senders = sorted({item["sender"] for item in items})
            sources = available_sources()
            active_source = next(source for source in sources if source["id"] == source_id)
            self.send_json(
                {
                    "emails": items,
                    "stats": dashboard_stats(items),
                    "senders": senders,
                    "sources": sources,
                    "active_source": active_source,
                }
            )
            return

        if path == "/api/reports":
            reports = load_weekly_reports()
            self.send_json(
                {
                    "reports": reports,
                    "stats": weekly_report_stats(reports),
                }
            )
            return

        if path.startswith("/api/"):
            self.send_error_json(HTTPStatus.NOT_FOUND, "Unknown API route")
            return

        requested = (DASHBOARD_DIR / path.lstrip("/")).resolve()
        try:
            requested.relative_to(DASHBOARD_DIR.resolve())
        except ValueError:
            self.send_error_json(HTTPStatus.FORBIDDEN, "Forbidden")
            return

        if requested.is_file():
            self.serve_file(requested)
            return

        self.send_error_json(HTTPStatus.NOT_FOUND, "File not found")

    def do_POST(self) -> None:
        parsed = urlparse(self.path)

        if parsed.path == "/api/context":
            payload = self.read_json_body()
            sender = str(payload.get("sender", "")).strip()
            query = str(payload.get("query", "What other issues has this sender had?")).strip()
            top_k = int(payload.get("top_k", 5))
            include_domain = bool(payload.get("include_domain", False))
            source_id = resolve_source_id(str(payload.get("source", "")).strip() or None)

            if not sender:
                self.send_error_json(HTTPStatus.BAD_REQUEST, "Sender is required")
                return

            emails = load_source_emails(source_id)
            retrieved = retrieve_sender_emails(
                emails=emails,
                sender_query=sender,
                query=query,
                top_k=top_k,
                include_domain=include_domain,
            )

            if not retrieved:
                self.send_json({"found": False, "message": f"No emails found for {sender}"})
                return

            email_state = load_email_state()
            context_triage: Dict[str, Dict[str, Any]] = {}
            state_changed = False
            for email in retrieved:
                triage, triage_changed = build_frozen_triage(email, source_id, email_state)
                context_triage[email["id"]] = triage
                state_changed = state_changed or triage_changed
            if state_changed:
                save_email_state(email_state)
            summary = summarize_sender_context(
                sender,
                query,
                retrieved,
                triaged=[context_triage[email["id"]] for email in retrieved],
            )
            effective_triage = {
                email["id"]: apply_resolution_state(email, context_triage[email["id"]], source_id, email_state)["triage"]
                for email in retrieved
            }
            resolved_keys = {
                state_key(source_id, email["id"])
                for email in retrieved
                if email_state.get(state_key(source_id, email["id"]), {}).get("resolved")
            }
            summary["possibly_unresolved_items"] = [
                item for item in summary["possibly_unresolved_items"] if state_key(source_id, item["email_id"]) not in resolved_keys
            ]
            summary["matched_emails"] = [
                {
                    **item,
                    "priority": effective_triage[item["email_id"]].get("priority") or "No status",
                    "status": effective_triage[item["email_id"]].get("status", "Open"),
                }
                for item in summary["matched_emails"]
            ]
            summary["found"] = True
            self.send_json(summary)
            return

        if parsed.path == "/api/triage":
            payload = self.read_json_body()
            email = {
                "id": "draft",
                "sender": str(payload.get("sender", "")).strip() or "Unknown Sender",
                "timestamp": str(payload.get("timestamp", "")).strip() or "2026-04-22T00:00:00",
                "subject": str(payload.get("subject", "")).strip() or "(no subject)",
                "body": str(payload.get("body", "")).strip(),
            }
            if not email["body"]:
                self.send_error_json(HTTPStatus.BAD_REQUEST, "Email body is required")
                return
            self.send_json({"email": email, "triage": triage_email(email)})
            return

        if parsed.path == "/api/resolve":
            payload = self.read_json_body()
            source_id = resolve_source_id(str(payload.get("source", "")).strip() or None)
            email_id = str(payload.get("email_id", "")).strip()
            resolved = bool(payload.get("resolved", True))

            if not email_id:
                self.send_error_json(HTTPStatus.BAD_REQUEST, "Email ID is required")
                return

            email_state = load_email_state()
            key = state_key(source_id, email_id)
            stored_state = email_state.get(key, {})
            if resolved:
                stored_state["resolved"] = True
                stored_state["resolved_at"] = datetime.now(timezone.utc).isoformat()
                stored_state["seen"] = True
                stored_state.setdefault("seen_at", stored_state["resolved_at"])
                stored_state.pop("follow_up_override", None)
            else:
                stored_state.pop("resolved", None)
                stored_state.pop("resolved_at", None)
            persist_email_state(email_state, key, stored_state)
            save_email_state(email_state)

            items = load_triaged_emails(source_id)
            updated_email = next((item for item in items if item["id"] == email_id), None)
            self.send_json(
                {
                    "ok": True,
                    "email": updated_email,
                    "stats": dashboard_stats(items),
                }
            )
            return

        if parsed.path == "/api/priority":
            payload = self.read_json_body()
            source_id = resolve_source_id(str(payload.get("source", "")).strip() or None)
            email_id = str(payload.get("email_id", "")).strip()
            selection = str(payload.get("priority", "auto")).strip() or "auto"

            if not email_id:
                self.send_error_json(HTTPStatus.BAD_REQUEST, "Email ID is required")
                return

            allowed = {"auto", "none", "High", "Medium", "Low"}
            if selection not in allowed:
                self.send_error_json(HTTPStatus.BAD_REQUEST, "Invalid priority selection")
                return

            email_state = load_email_state()
            key = state_key(source_id, email_id)
            stored_state = email_state.get(key, {})

            if selection == "auto":
                stored_state.pop("priority_override", None)
            elif selection == "none":
                stored_state["priority_override"] = None
            else:
                stored_state["priority_override"] = selection

            persist_email_state(email_state, key, stored_state)
            save_email_state(email_state)

            items = load_triaged_emails(source_id)
            updated_email = next((item for item in items if item["id"] == email_id), None)
            self.send_json(
                {
                    "ok": True,
                    "email": updated_email,
                    "stats": dashboard_stats(items),
                }
            )
            return

        if parsed.path == "/api/batch-update":
            payload = self.read_json_body()
            source_id = resolve_source_id(str(payload.get("source", "")).strip() or None)
            email_ids = payload.get("email_ids", [])
            action = str(payload.get("action", "")).strip()
            value = payload.get("value")

            if not isinstance(email_ids, list) or not email_ids:
                self.send_error_json(HTTPStatus.BAD_REQUEST, "Email IDs are required")
                return

            valid_actions = {"priority", "status"}
            if action not in valid_actions:
                self.send_error_json(HTTPStatus.BAD_REQUEST, "Invalid batch action")
                return

            email_state = load_email_state()
            updated_ids: List[str] = []
            now_iso = datetime.now(timezone.utc).isoformat()

            for email_id in [str(item).strip() for item in email_ids if str(item).strip()]:
                key = state_key(source_id, email_id)
                stored_state = email_state.get(key, {})

                if action == "priority":
                    if value not in {"High", "Medium", "Low", "none", "auto"}:
                        self.send_error_json(HTTPStatus.BAD_REQUEST, "Invalid batch priority")
                        return
                    if value == "auto":
                        stored_state.pop("priority_override", None)
                    elif value == "none":
                        stored_state["priority_override"] = None
                    else:
                        stored_state["priority_override"] = str(value)

                if action == "status":
                    if value not in {"resolved", "follow_up"}:
                        self.send_error_json(HTTPStatus.BAD_REQUEST, "Invalid batch status")
                        return
                    if value == "resolved":
                        stored_state["resolved"] = True
                        stored_state["resolved_at"] = now_iso
                        stored_state["seen"] = True
                        stored_state.setdefault("seen_at", now_iso)
                        stored_state.pop("follow_up_override", None)
                    elif value == "follow_up":
                        stored_state.pop("resolved", None)
                        stored_state.pop("resolved_at", None)
                        stored_state["follow_up_override"] = True

                persist_email_state(email_state, key, stored_state)
                updated_ids.append(email_id)

            save_email_state(email_state)

            items = load_triaged_emails(source_id)
            self.send_json(
                {
                    "ok": True,
                    "updated_ids": updated_ids,
                    "emails": items,
                    "stats": dashboard_stats(items),
                }
            )
            return

        if parsed.path == "/api/seen":
            payload = self.read_json_body()
            source_id = resolve_source_id(str(payload.get("source", "")).strip() or None)
            email_id = str(payload.get("email_id", "")).strip()

            if not email_id:
                self.send_error_json(HTTPStatus.BAD_REQUEST, "Email ID is required")
                return

            email_state = load_email_state()
            key = state_key(source_id, email_id)
            stored_state = email_state.get(key, {})
            stored_state["seen"] = True
            stored_state["seen_at"] = datetime.now(timezone.utc).isoformat()
            email_state[key] = stored_state
            save_email_state(email_state)

            items = load_triaged_emails(source_id)
            updated_email = next((item for item in items if item["id"] == email_id), None)
            self.send_json(
                {
                    "ok": True,
                    "email": updated_email,
                    "stats": dashboard_stats(items),
                }
            )
            return

        if parsed.path == "/api/resolve-all":
            payload = self.read_json_body()
            source_id = resolve_source_id(str(payload.get("source", "")).strip() or None)
            emails = load_source_emails(source_id)
            email_state = load_email_state()
            resolved_count = 0
            resolved_at = datetime.now(timezone.utc).isoformat()
            state_changed = False

            for email in emails:
                triage, triage_changed = build_frozen_triage(email, source_id, email_state)
                state_changed = state_changed or triage_changed
                effective_item = apply_resolution_state(email, triage, source_id, email_state)
                if not effective_item["triage"].get("follow_up_required"):
                    continue
                key = state_key(source_id, email["id"])
                stored_state = email_state.get(key, {})
                if stored_state.get("resolved"):
                    continue
                stored_state["resolved"] = True
                stored_state["resolved_at"] = resolved_at
                stored_state["seen"] = True
                stored_state.setdefault("seen_at", resolved_at)
                stored_state.pop("follow_up_override", None)
                email_state[key] = stored_state
                resolved_count += 1

            if state_changed:
                save_email_state(email_state)
            save_email_state(email_state)

            items = load_triaged_emails(source_id)
            self.send_json(
                {
                    "ok": True,
                    "resolved_count": resolved_count,
                    "emails": items,
                    "stats": dashboard_stats(items),
                }
            )
            return

        self.send_error_json(HTTPStatus.NOT_FOUND, "Unknown API route")

    def read_json_body(self) -> Dict[str, Any]:
        length = int(self.headers.get("Content-Length", "0"))
        raw = self.rfile.read(length).decode("utf-8") if length else "{}"
        try:
            parsed = json.loads(raw)
        except json.JSONDecodeError:
            return {}
        return parsed if isinstance(parsed, dict) else {}

    def serve_file(self, path: Path) -> None:
        content = path.read_bytes()
        content_type = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
        if path.suffix == ".js":
            content_type = "text/javascript; charset=utf-8"
        elif path.suffix in {".html", ".css", ".svg"}:
            content_type = f"{content_type}; charset=utf-8"

        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(content)))
        self.send_header("Cache-Control", "no-store, no-cache, must-revalidate, max-age=0")
        self.send_header("Pragma", "no-cache")
        self.send_header("Expires", "0")
        self.end_headers()
        self.wfile.write(content)

    def send_json(self, data: Any, status: HTTPStatus = HTTPStatus.OK) -> None:
        body = json.dumps(data, ensure_ascii=True).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store, no-cache, must-revalidate, max-age=0")
        self.send_header("Pragma", "no-cache")
        self.send_header("Expires", "0")
        self.end_headers()
        self.wfile.write(body)

    def send_error_json(self, status: HTTPStatus, message: str) -> None:
        self.send_json({"error": message}, status)

    def log_message(self, fmt: str, *args: Any) -> None:
        print(f"{self.address_string()} - {fmt % args}")


def main() -> None:
    import argparse

    parser = argparse.ArgumentParser(description="Run the local email triage dashboard")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args()

    server = ThreadingHTTPServer((args.host, args.port), DashboardHandler)
    print(f"Dashboard running at http://{args.host}:{args.port}")
    print("Press Ctrl+C to stop.")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopping dashboard.")
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
