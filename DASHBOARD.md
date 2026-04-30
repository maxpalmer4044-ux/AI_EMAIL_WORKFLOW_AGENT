# Dashboard

Run from this folder:

```powershell
.\run_dashboard.bat
```

Then open:

```text
http://127.0.0.1:8765
```

The launcher uses Python's no-bytecode mode so OneDrive does not need to write
`__pycache__` files.

The dashboard includes:

- triaged inbox
- priority, sender, follow-up, and search filters
- email detail view
- draft email triage
- user-triggered sender context retrieval
