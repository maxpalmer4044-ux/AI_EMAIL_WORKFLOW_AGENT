# Outlook Setup

The dashboard can read Outlook/Microsoft 365 mail through Microsoft Graph.
It is read-only and requests `Mail.Read`, `User.Read`, and `offline_access`.

## 1. Create a Microsoft app registration

In Microsoft Entra admin center:

1. Create an app registration.
2. Copy the **Application (client) ID**.
3. Set supported account types to the account types you need.
4. Under authentication, enable public client/native flows.
5. Add delegated Microsoft Graph permission: `Mail.Read`.

No client secret is needed for this local desktop-style connector.

## 2. Create local config

```powershell
python -B .\outlook_connector.py init
```

Then edit:

```text
config\outlook_accounts.json
```

Replace `PASTE_APPLICATION_CLIENT_ID_HERE` with your Application/client ID.

To connect multiple Outlook accounts, add more entries:

```json
{
  "name": "second-outlook",
  "client_id": "SAME_OR_OTHER_CLIENT_ID",
  "tenant": "common",
  "mail_folder": "inbox",
  "max_messages": 50
}
```

Use `tenant: "common"` for personal plus work/school accounts, `consumers`
for personal Microsoft accounts only, or your tenant ID for one organization.

## 3. Sign in

```powershell
python -B .\outlook_connector.py auth
```

Microsoft will show a code and a sign-in URL. Complete that sign-in in your
browser. Tokens are saved locally in `.tokens\`.

## 4. Sync mail

```powershell
.\sync_outlook.bat
```

This writes:

```text
data\outlook_emails.json
```

The dashboard automatically uses `data\outlook_emails.json` when it exists.
Refresh the dashboard after syncing.

## Useful commands

```powershell
python -B .\outlook_connector.py status
python -B .\outlook_connector.py sync --account main-outlook
python -B .\outlook_connector.py auth --force
```
