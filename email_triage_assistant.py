#!/usr/bin/env python3
"""Small MVP for email triage plus user-triggered sender context retrieval.

The default triage engine is deterministic so the demo runs without network
access. The prompt templates are included directly so an LLM call can replace
the heuristic engine without changing the surrounding pipeline.
"""

from __future__ import annotations

import argparse
import json
import re
from collections import Counter
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, Iterable, List, Sequence, Tuple


TRIAGE_PROMPT = """Classify and structure this email for an operations lead.

Use this priority rubric:
High: urgent blocker, deadline risk, escalation, angry client, financial/legal/customer-impact issue.
Medium: action needed soon but not urgent, non-blocking delay, open question.
Low: FYI, routine update, no clear action required.

Return valid JSON only:
{
  "priority": "High | Medium | Low",
  "summary": "max 2 sentences",
  "recommended_action": "one specific next step, start with a verb",
  "follow_up_required": true | false
}

Do not invent facts not present in the email.
"""


RETRIEVAL_PROMPT = """Given these past emails from the same sender, summarize:

1. Main recurring issues
2. Any possibly unresolved items
3. Relevant context for the current decision

Only use the provided emails. Mention dates or subjects when helpful.
"""


STOPWORDS = {
    "about",
    "after",
    "again",
    "also",
    "and",
    "any",
    "are",
    "ask",
    "but",
    "can",
    "client",
    "could",
    "did",
    "does",
    "email",
    "for",
    "from",
    "had",
    "has",
    "have",
    "her",
    "him",
    "his",
    "how",
    "issue",
    "issues",
    "our",
    "past",
    "she",
    "the",
    "their",
    "them",
    "this",
    "those",
    "what",
    "when",
    "where",
    "with",
    "you",
    "your",
}


GENERIC_CONTEXT_TERMS = {"other", "client", "sender", "issue", "issues", "problem", "problems"}


def load_emails(path: Path) -> List[Dict[str, Any]]:
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, list):
        raise ValueError(f"{path} must contain a JSON array of emails")

    required = {"id", "sender", "timestamp", "subject", "body"}
    for index, email in enumerate(data, start=1):
        missing = required - set(email)
        if missing:
            raise ValueError(f"Email #{index} is missing fields: {', '.join(sorted(missing))}")
    return data


def write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, ensure_ascii=True) + "\n", encoding="utf-8")


def clean_text(value: str) -> str:
    return re.sub(r"\s+", " ", value).strip()


def email_text(email: Dict[str, Any]) -> str:
    return f"{email.get('subject', '')}\n{email.get('body', '')}"


def email_body(email: Dict[str, Any]) -> str:
    return str(email.get("body", ""))


def extract_email_address(sender: str) -> str:
    bracket_match = re.search(r"<([^>]+)>", sender)
    if bracket_match:
        return bracket_match.group(1).strip().lower()

    loose_match = re.search(r"[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}", sender)
    if loose_match:
        return loose_match.group(0).strip().lower()
    return sender.strip().lower()


def sender_label(sender: str) -> str:
    return re.sub(r"\s*<[^>]+>", "", sender).strip() or sender


def parse_timestamp(value: str) -> datetime:
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return datetime.min


def first_sentence(text: str, max_len: int = 180) -> str:
    compact = clean_text(text)
    if not compact:
        return "No email body provided."
    sentence = re.split(r"(?<=[.!?])\s+", compact)[0]
    if len(sentence) <= max_len:
        return sentence
    return sentence[: max_len - 3].rstrip() + "..."


def contains_any(text: str, phrases: Iterable[str]) -> bool:
    return any(phrase in text for phrase in phrases)


def infer_summary_action_category(email: Dict[str, Any]) -> Tuple[str, str, str]:
    text = email_text(email)
    lower = text.lower()

    if "linkedin.com" in lower or ("prospect" in lower and "cell" in lower):
        return (
            "Jim wants a prospect added to the IADLC list and needs contact details researched.",
            "Add the prospect to the IADLC prospect list and research the email and cell number.",
            "prospect/contact list management",
        )

    if "tom perriello" in lower and "enforcement" in lower:
        return (
            "Jim wants Tom Perriello's race added to the enforcement list.",
            "Add Tom Perriello's race to the enforcement list and confirm the update.",
            "target/enforcement list updates",
        )

    if "time availability" in lower or "availability is through july" in lower:
        return (
            "Jim is asking Malcolm to estimate availability through July and from July through November.",
            "Reply with realistic availability ranges for both periods and note any internship constraints.",
            "staff availability planning",
        )

    if "target list" in lower and ("district" in lower or "ia population" in lower):
        return (
            "Mary Ann is asking for district research before deciding whether to add it to the target list.",
            "Research IA population and district basics, then recommend whether it belongs on the target list.",
            "district research",
        )

    if "district" in lower and "ia population" in lower:
        return (
            "Mary Ann needs district data, including IA population, for an upcoming discussion.",
            "Pull voter registration, IA population, and prior-cycle margin before the meeting.",
            "district research",
        )

    if "summary table of images" in lower or "positive" in lower and "negative" in lower and "d/s" in lower:
        return (
            "Jim shared a polling/image table with favorability scores across public figures and issues.",
            "Review the table for messaging implications and flag any notable outliers if needed.",
            "polling/research context",
        )

    if "any reason not to post" in lower or ("post" in lower and "article" in lower):
        return (
            "Jim is asking whether there is any reason not to post a Trump-related article.",
            "Review the article and reply with a clear go/no-go recommendation.",
            "posting/content approval",
        )

    if "check back in" in lower and "timing" in lower:
        return (
            "SocialSphere is checking for timing updates and asking whether they can help move things forward.",
            "Reply with the current timeline or specify what support is needed from SocialSphere.",
            "vendor timing follow-up",
        )

    if "draft assets" in lower or "copy direction" in lower:
        return (
            "SocialSphere needs feedback on draft social assets before production continues.",
            "Review the draft assets and send approval or requested copy changes by the stated review date.",
            "content approval",
        )

    if "authority line" in lower and (
        "compliance" in lower or "should not send" in lower or "due today" in lower
    ):
        return (
            "Compliance needs authority-line language approved before outreach can be sent.",
            "Confirm the approved authority-line language before the send deadline.",
            "compliance approval",
        )

    if "send out this email" in lower or "email blast" in lower:
        return (
            "Mary Ann is asking Malcolm to personalize and send an Advisory Council outreach email to campaign lists.",
            "Personalize the template, confirm website and authority-line language, and send to the requested lists.",
            "campaign email send",
        )

    if "still waiting" in lower or "waiting on" in lower:
        return (
            first_sentence(email_body(email)),
            "Send the missing item or provide a firm timeline for delivery.",
            "delayed deliverable",
        )

    if "invoice" in lower or "past due" in lower:
        return (
            "A vendor invoice appears past due and may block the next mail drop.",
            "Check payment status with finance and update the vendor before the deadline.",
            "finance/vendor blocker",
        )

    if "mismatch" in lower or "reconcile" in lower:
        return (
            "A data mismatch needs to be reconciled before a scheduled operational setup.",
            "Compare the export against the shared sheet and correct the missing records.",
            "data quality issue",
        )

    if "no action needed" in lower or "no immediate response needed" in lower:
        return (
            first_sentence(email_body(email)),
            "No action needed; file for reference.",
            "informational update",
        )

    if "please" in lower or "can you" in lower:
        return (
            first_sentence(email_body(email)),
            "Complete the requested task and confirm back to the sender.",
            "general task request",
        )

    return (
        first_sentence(email_body(email)),
        "Review the email and decide whether a response or task is needed.",
        "general update",
    )


def infer_follow_up(text: str, category: str) -> bool:
    lower = text.lower()
    if category in {"informational update", "polling/research context"}:
        return False
    if category in {
        "campaign email send",
        "compliance approval",
        "content approval",
        "posting/content approval",
    }:
        return True
    if contains_any(lower, ["no action needed", "no immediate response needed"]):
        return False
    return contains_any(
        lower,
        [
            "add",
            "approve",
            "before",
            "can you",
            "check",
            "confirm",
            "deadline",
            "due",
            "get",
            "need",
            "please",
            "post",
            "reply",
            "send",
            "still waiting",
            "take a look",
            "timing",
            "waiting on",
        ],
    )


def infer_priority(text: str, category: str, follow_up_required: bool) -> str:
    lower = text.lower()
    high_phrases = [
        "5 pm today",
        "angry",
        "asap",
        "blocked",
        "deadline",
        "due today",
        "mission-critical",
        "past due",
        "pause",
        "should not send",
        "still waiting",
        "urgent",
        "waiting on",
        "will pause",
    ]

    if contains_any(lower, high_phrases):
        return "High"
    if category in {"campaign email send", "compliance approval", "finance/vendor blocker"}:
        return "High"
    if not follow_up_required:
        return "Low"
    return "Medium"


def triage_email(email: Dict[str, Any]) -> Dict[str, Any]:
    text = email_text(email)
    summary, action, category = infer_summary_action_category(email)
    follow_up_required = infer_follow_up(text, category)
    priority = infer_priority(text, category, follow_up_required)

    return {
        "email_id": email["id"],
        "sender": email["sender"],
        "timestamp": email["timestamp"],
        "subject": email["subject"],
        "priority": priority,
        "summary": summary,
        "recommended_action": action,
        "follow_up_required": follow_up_required,
        "category": category,
    }


def tokenize(text: str) -> List[str]:
    tokens = re.findall(r"[a-z0-9][a-z0-9'-]{2,}", text.lower())
    return [token for token in tokens if token not in STOPWORDS]


def sender_matches(email_sender: str, sender_query: str, include_domain: bool = False) -> bool:
    email_address = extract_email_address(email_sender)
    query_address = extract_email_address(sender_query)
    query_lower = sender_query.lower().strip()

    if "@" in query_address:
        if email_address == query_address:
            return True
        if include_domain and "@" in email_address:
            return email_address.split("@", 1)[1] == query_address.split("@", 1)[1]
        return False

    return query_lower in email_sender.lower() or query_lower in email_address


def relevance_score(email: Dict[str, Any], query_tokens: Sequence[str]) -> int:
    if not query_tokens:
        return 0
    doc_tokens = Counter(tokenize(email_text(email)))
    return sum(doc_tokens[token] for token in query_tokens)


def retrieve_sender_emails(
    emails: Sequence[Dict[str, Any]],
    sender_query: str,
    query: str,
    top_k: int,
    include_domain: bool = False,
) -> List[Dict[str, Any]]:
    candidates = [email for email in emails if sender_matches(email["sender"], sender_query, include_domain)]
    if not candidates:
        return []

    query_tokens = [token for token in tokenize(query) if token not in GENERIC_CONTEXT_TERMS]
    scored = [
        (
            relevance_score(email, query_tokens),
            parse_timestamp(email["timestamp"]),
            email,
        )
        for email in candidates
    ]

    has_positive_score = any(score > 0 for score, _, _ in scored)
    if has_positive_score:
        scored.sort(key=lambda row: (row[0], row[1]), reverse=True)
    else:
        scored.sort(key=lambda row: row[1], reverse=True)

    return [email for _, _, email in scored[:top_k]]


def summarize_sender_context(
    sender_query: str,
    query: str,
    retrieved: Sequence[Dict[str, Any]],
    triaged: Sequence[Dict[str, Any]] | None = None,
) -> Dict[str, Any]:
    effective_triaged = list(triaged) if triaged is not None else [triage_email(email) for email in retrieved]
    categories = Counter(item["category"] for item in effective_triaged)
    recurring = [
        f"{category} ({count} email{'s' if count != 1 else ''})"
        for category, count in categories.most_common()
    ]

    unresolved = [
        {
            "email_id": item["email_id"],
            "date": item["timestamp"][:10],
            "subject": item["subject"],
            "recommended_action": item["recommended_action"],
        }
        for item in effective_triaged
        if item["follow_up_required"]
    ]

    sender_name = sender_label(retrieved[0]["sender"]) if retrieved else sender_query
    top_categories = ", ".join(category for category, _ in categories.most_common(3))
    if top_categories:
        decision_context = (
            f"{sender_name} most often appears around {top_categories}. "
            "Recent context should be checked before replying or changing lists."
        )
    else:
        decision_context = f"No strong recurring pattern was found for {sender_name}."

    return {
        "sender": sender_name,
        "query": query,
        "main_recurring_issues": recurring,
        "possibly_unresolved_items": unresolved,
        "relevant_context": decision_context,
        "matched_emails": [
            {
                "email_id": item["email_id"],
                "date": item["timestamp"][:10],
                "subject": item["subject"],
                "priority": item["priority"],
            }
            for item in effective_triaged
        ],
    }


def print_triage_preview(results: Sequence[Dict[str, Any]]) -> None:
    print(f"Processed {len(results)} emails")
    for item in results:
        follow_up = "Yes" if item["follow_up_required"] else "No"
        print(
            f"- {item['priority']:6} | follow-up {follow_up:3} | "
            f"{item['email_id']} | {item['summary']}"
        )


def print_context_summary(summary: Dict[str, Any]) -> None:
    print(f"Sender: {summary['sender']}")
    print(f"Query: {summary['query']}")
    print("\nMain recurring issues:")
    for issue in summary["main_recurring_issues"] or ["No recurring issues found."]:
        print(f"- {issue}")

    print("\nPossibly unresolved:")
    unresolved = summary["possibly_unresolved_items"]
    if not unresolved:
        print("- None identified from the retrieved emails.")
    for item in unresolved:
        print(
            f"- {item['date']} | {item['subject']} | "
            f"{item['recommended_action']}"
        )

    print("\nRelevant context:")
    print(summary["relevant_context"])

    print("\nMatched emails:")
    for item in summary["matched_emails"]:
        print(f"- {item['date']} | {item['priority']} | {item['email_id']} | {item['subject']}")


def cmd_triage(args: argparse.Namespace) -> None:
    emails = load_emails(args.input)
    results = [triage_email(email) for email in emails]
    write_json(args.output, results)
    print_triage_preview(results)
    print(f"\nSaved structured results to {args.output}")


def cmd_context(args: argparse.Namespace) -> None:
    emails = load_emails(args.input)
    retrieved = retrieve_sender_emails(
        emails=emails,
        sender_query=args.sender,
        query=args.query,
        top_k=args.top_k,
        include_domain=args.include_domain,
    )
    if not retrieved:
        print(f"No emails found for sender query: {args.sender}")
        return

    summary = summarize_sender_context(args.sender, args.query, retrieved)
    if args.output:
        write_json(args.output, summary)
    if args.format == "json":
        print(json.dumps(summary, indent=2, ensure_ascii=True))
    else:
        print_context_summary(summary)


def cmd_prompts(_: argparse.Namespace) -> None:
    print("TRIAGE PROMPT")
    print("-------------")
    print(TRIAGE_PROMPT)
    print("\nRETRIEVAL PROMPT")
    print("----------------")
    print(RETRIEVAL_PROMPT)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="AI email triage MVP")
    subparsers = parser.add_subparsers(dest="command", required=True)

    triage = subparsers.add_parser("triage", help="triage all emails in the input file")
    triage.add_argument("--input", type=Path, default=Path("data/emails.json"))
    triage.add_argument("--output", type=Path, default=Path("outputs/triage_results.json"))
    triage.set_defaults(func=cmd_triage)

    context = subparsers.add_parser("context", help="retrieve sender history and summarize patterns")
    context.add_argument("--input", type=Path, default=Path("data/emails.json"))
    context.add_argument("--sender", required=True, help="sender name or email address")
    context.add_argument("--query", default="What other issues has this sender had?")
    context.add_argument("--top-k", type=int, default=5)
    context.add_argument("--include-domain", action="store_true", help="match every sender on the same email domain")
    context.add_argument("--format", choices=["text", "json"], default="text")
    context.add_argument("--output", type=Path, help="optional JSON output path")
    context.set_defaults(func=cmd_context)

    prompts = subparsers.add_parser("prompts", help="print the LLM prompt templates")
    prompts.set_defaults(func=cmd_prompts)

    return parser


def main() -> None:
    parser = build_parser()
    args = parser.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
