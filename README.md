# AI Email Triage Assistant MVP

This is a small runnable MVP for an operations lead email assistant.

It keeps the two workflows separate:

- **Triage:** process each email independently and return priority, summary, recommended action, and follow-up flag.
- **Context retrieval:** only runs when the user asks about a sender's history.

The demo uses a deterministic triage engine so it runs without API keys or package installs. The LLM prompt templates are included in `email_triage_assistant.py` under `TRIAGE_PROMPT` and `RETRIEVAL_PROMPT`.

## Files

- `data/emails.json` - pasted sample emails plus generated fake examples.
- `email_triage_assistant.py` - CLI for triage and sender context retrieval.
- `outputs/` - generated results.

## Run triage

```powershell
python .\email_triage_assistant.py triage --input .\data\emails.json --output .\outputs\triage_results.json
```

## Ask for sender context

```powershell
python .\email_triage_assistant.py context --sender "jcrosapepe@yahoo.com" --query "What other issues has this sender had?"
```

```powershell
python .\email_triage_assistant.py context --sender "James McClain" --query "What timing or deliverable issues has this sender raised?"
```

## Show prompt templates

```powershell
python .\email_triage_assistant.py prompts
```

## Data schema

Each email has:

```json
{
  "id": "real-001",
  "sender": "Name <email@example.com>",
  "timestamp": "2026-04-21T09:12:00-04:00",
  "subject": "Subject line",
  "body": "Email body"
}
```
