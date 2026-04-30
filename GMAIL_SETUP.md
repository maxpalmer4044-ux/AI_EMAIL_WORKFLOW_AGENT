# Gmail Setup

The dashboard can read Gmail through the Gmail API. It is read-only and requests
only:

```text
https://www.googleapis.com/auth/gmail.readonly
```

## 1. Create Google OAuth credentials

In Google Cloud Console:

1. Create or choose a Google Cloud project.
2. Enable the **Gmail API**.
3. Configure the OAuth consent screen.
4. Create an OAuth client ID.
5. Choose **Desktop app** as the application type.
6. Download the JSON credentials file.

Save that file in this project as something like:

```text
config\google_credentials_main.json
```

## 2. Create local config

```powershell
python -B .\gmail_connector.py init
```

Then edit:

```text
config\gmail_accounts.json
```

Make sure `credentials_path` points to the downloaded credentials file:

```json
{
  "name": "main-gmail",
  "credentials_path": "config/google_credentials_main.json",
  "query": "in:inbox newer_than:30d",
  "max_messages": 50
}
```

To connect multiple Gmail accounts, add more entries with different names and
credential files.

## 3. Sign in

```powershell
python -B .\gmail_connector.py auth
```

The terminal will print a Google sign-in URL. Open it, approve the read-only
Gmail access, and wait for the success page.

## 4. Sync mail

```powershell
.\sync_gmail.bat
```

This writes:

```text
data\gmail_emails.json
```

The dashboard automatically reads synced Gmail and Outlook files when they
exist. Refresh the dashboard after syncing.

## Useful commands

```powershell
python -B .\gmail_connector.py status
python -B .\gmail_connector.py sync --account main-gmail
python -B .\gmail_connector.py auth --force
```

## Fix: "Access blocked" / Error 403

If Google says the desktop app has not completed verification and can only be
used by developer-approved testers, the OAuth app is still in Testing mode.

Fastest fix:

1. Open Google Cloud Console.
2. Go to **APIs & Services** -> **OAuth consent screen**.
3. Open **Audience** or **Test users**.
4. Add the Gmail address you are trying to connect.
5. Save.
6. Run:

```powershell
python -B .\gmail_connector.py auth --force
```

For a personal/local tool, adding yourself as a test user is enough. If you
later publish the OAuth app to production, Google may require verification for
restricted Gmail scopes.
