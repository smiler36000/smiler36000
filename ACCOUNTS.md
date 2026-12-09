# Accounts and data isolation (Phase A)

## Two modes

| | Desktop mode (default) | Server mode |
|---|---|---|
| Switch | `CLIPPILOT_AUTH` unset or `off` | `CLIPPILOT_AUTH=on` |
| Sign-in | None, works exactly as before | Required for every `/api` route except sign-in itself and the health check |
| Who owns data | The built-in admin account `owner` | Each account owns its own projects |
| Other computers | Refused (only `127.0.0.1` / `localhost`) | Allowed (put HTTPS in front, see Phase D) |

Your existing projects, assistant sessions, URL imports and brand kits all
belong to `owner`. Nothing was deleted. The database was backed up first
(`backend\app\database.db.bak-accounts-*`).

## What each account can see

Each account sees only what it owns, including projects, videos, transcripts,
jobs, clips, exports, YouTube packages, undo history, assistant chats and
tasks, URL imports and brand kits. **Administrators too:** an admin can
manage accounts but can't open other people's videos.

How it's enforced: every database query made for a request is filtered by
its owner in one central place (`app/database.py`, `_owner_filter`), not route by
route. Someone else's item behaves exactly like one that doesn't exist (404), so
ids can't be probed. Background jobs (rendering, transcription) work on
whatever they were given, after the request that queued them was checked.

Other server-wide things:
- **Settings** apply to the whole server, so only an admin can change them.
- **Server folder paths** are hidden from non-admins.
- **A brand kit** is only ever applied to its owner's clips.

## Sign-in security

- **Passwords:** scrypt hashes with a random salt (Python standard library, no new packages). At least 10 characters.
- **Sessions:** a random token in an HttpOnly cookie (`cp_session`, SameSite=Lax, Secure over HTTPS), valid 30 days. Only a SHA-256 of it is stored. An `Authorization: Bearer` header also works.
- **Brute force:** after 8 failed sign-ins per username and address, that pair is blocked for 15 minutes.
- **Cross-site requests:** changes made with the cookie from another site are refused (Origin check plus SameSite).
- **Sign-out:** changing your password signs out your other browsers, and disabling an account ends its sessions at once.
- **New accounts:** invite-only. The admin makes single-use codes that expire, and only a hash is stored.
- **First admin password:** it can only be set on the server itself with the command below, never through the website.

## Admin commands (on the server)

```powershell
cd "D:\CLIP PLOTAI\ClipPilot AI\backend"; .\venv\Scripts\python.exe -m app.manage set-password owner
```

The other commands are `users`, `create-user NAME [--admin]`, `invite [--note TEXT] [--days N]`, `disable NAME` and `enable NAME`.
Invites can also be made on the **Account** page in the app, which appears in the sidebar in server mode.

## Trying server mode on this PC

```powershell
cd "D:\CLIP PLOTAI\ClipPilot AI\backend"; .\venv\Scripts\python.exe -m app.manage set-password owner
```

```powershell
cd "D:\CLIP PLOTAI\ClipPilot AI\backend"; $env:CLIPPILOT_AUTH="on"; .\venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Then open http://127.0.0.1:8000 and sign in as `owner`. Close that window and
use `start.ps1` to go back to desktop mode.

## Tests

- `tests/test_accounts.py` (20 unit tests):
  - Every one of the 13 data tables is isolated for reads, lookups by id, counts, joins, bulk updates and bulk deletes.
  - The owner is set automatically on new rows, and project names are unique per owner.
  - Covers password hashing, sessions, expiry, throttling, disabled accounts, invites (single use, expiry), password change and per-owner brand kits.
- `tests/e2e_isolation.py` (live server, `CLIPPILOT_AUTH=on`, throw-away database):
  - Bob calls **every** API route that takes an id with alice's ids, using every method (76 calls). He also calls every list route and every route that takes ids in its query or body.
  - Bob never gets alice's data, and alice's data and files are unchanged afterwards.
  - Also covers sign-in required on all routes, admin-only pages, the cross-site block, bearer tokens, sign-out, invites and disabling.
