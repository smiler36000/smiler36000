# Putting ClipPilot AI online: step-by-step guide

For a beginner. It takes about an hour, plus any waiting for Oracle to have a
free server available. Cost: GH₵0/month if you stay on Oracle's Always Free
resources (see `DEPLOYMENT_READINESS.md` §7 for the risks, such as the card check
at sign-up).

> **Status:** these files were written in Phase D and checked on Windows
> (syntax, settings consistency, the backup's database check). They have
> **not yet run on a real Linux server.** That is Phase E (a test under WSL2
> on D:) and Phase F (the Oracle VM), each with your go-ahead.

What you end up with:

```
Browser ──https──> your-address.sslip.io ──> Oracle VM (Ubuntu 24.04 ARM, 2 cores / 12 GB)
                                             Caddy: HTTPS certificate, renewed automatically
                                             └─ ClipPilot (app + job queue), web pages included
                                                └─ /srv/clippilot/data: database, uploads, exports, models
                                             Nightly backup at 03:30 UTC (+ optional off-server copy)
```

The server delivers the web pages itself, so sign-in cookies just work
(`LINUX_AND_FRONTEND.md` §3 explains why the Cloudflare Pages + separate API
split breaks sign-in in some browsers). Cloudflare Pages remains an option
later if you buy a domain.

---

## Part 1: Make an SSH key on your PC (once)

An SSH key is how you log in to the server: a pair of files, one secret
(stays on your PC) and one public (given to Oracle). It's safer than a password.

In PowerShell:

```powershell
New-Item -ItemType Directory -Force "D:\CLIP PLOTAI\ssh"
```

```powershell
ssh-keygen -t ed25519 -f "D:\CLIP PLOTAI\ssh\clippilot-oracle" -C clippilot-oracle
```

Press Enter twice for no passphrase (or type one and remember it).

This makes `clippilot-oracle` (secret: never share it, never put it in Git)
and `clippilot-oracle.pub` (public). Windows' SSH refuses a secret key others
can read, so lock it to your account:

```powershell
icacls "D:\CLIP PLOTAI\ssh\clippilot-oracle" /inheritance:r /grant:r "$($env:USERNAME):R"
```

## Part 2: Create the server on Oracle Cloud

You do this part yourself (sign-ups and card details are yours to enter).

1. Sign up at **cloud.oracle.com** (Always Free account). Choose your
   **home region** carefully: it can't be changed. From Ghana, try
   **UK South (London)**, **Germany Central (Frankfurt)** or **South Africa
   (Johannesburg)**.
2. Menu → **Compute → Instances → Create instance**.
   - **Name:** clippilot
   - **Image:** click *Change image* → **Canonical Ubuntu 24.04** (not "Minimal").
   - **Shape:** *Change shape* → **Ampere** → **VM.Standard.A1.Flex**, **2 OCPUs**, **12 GB memory**.
     It should say "Always Free-eligible".
   - **Networking:** keep the defaults (a new virtual cloud network, public subnet), **assign a public IPv4 address**.
   - **SSH keys:** *Upload public key files* → choose `D:\CLIP PLOTAI\ssh\clippilot-oracle.pub`.
   - **Boot volume:** *Specify a custom boot volume size* → **150 GB** (the free allowance is 200 GB in total).
   - **Create.** If you see **"Out of capacity"**, try another availability domain or try again later (it can take days in busy regions).
3. When it's **Running**, copy its **Public IP address**, e.g. `203.0.113.7`.
4. **Open the web ports in Oracle's network firewall:** on the instance page →
   the **subnet** link → **Security Lists** → *Default Security List* →
   **Add Ingress Rules**, twice:
   - Source CIDR `0.0.0.0/0`, IP Protocol TCP, Destination port **80**
   - Source CIDR `0.0.0.0/0`, IP Protocol TCP, Destination port **443**

   (Port 22 for SSH is already there. The install script opens 80/443 in
   the server's own firewall too; both are needed.)

## Part 3: Log in

```powershell
ssh -i "D:\CLIP PLOTAI\ssh\clippilot-oracle" ubuntu@203.0.113.7
```

(Use your IP. Type `yes` the first time.) You're now typing on the server.
`exit` logs out.

## Part 4: Install ClipPilot

Your free web address is your IP with dashes plus `.sslip.io`. For
`203.0.113.7` that's `203-0-113-7.sslip.io`. Nothing to register: sslip.io
answers with the IP that's in the name.

On the server:

```bash
curl -fsSLO https://raw.githubusercontent.com/smiler36000/smiler36000/main/deploy/install.sh
```

```bash
sudo bash install.sh --site 203-0-113-7.sslip.io
```

It takes 10–20 minutes. It installs Python, FFmpeg, fonts, Caddy and Node.js
(to build the web pages), sets up the service, nightly backups, HTTPS and
firewall, and turns on automatic security updates. It prints **"All done"** at
the end. It's safe to run again if something stopped it.

(If the GitHub repository is private, see *Private repository* below.)

## Part 5: First sign-in

1. Set the admin password (typed twice, not shown):
   ```bash
   sudo /opt/clippilot/deploy/manage.sh set-password owner
   ```
2. Open **https://203-0-113-7.sslip.io** in your browser and sign in as
   **owner**. The first visit can take a minute while the certificate is issued.
3. Invite someone (each code works once, for 7 days here):
   ```bash
   sudo /opt/clippilot/deploy/manage.sh invite --note "Ama" --days 7
   ```
   They open the site, choose *Create account* and enter the code.

Whisper's `tiny` model (~75 MB) downloads automatically from Hugging Face the
first time a video is analysed.

## Everyday tasks

| Task | Command (on the server) |
|---|---|
| Is it running? | `sudo systemctl status clippilot` |
| Live log | `sudo journalctl -u clippilot -f` (Ctrl+C to stop) |
| Restart | `sudo systemctl restart clippilot` |
| Change settings | `sudo nano /etc/clippilot/clippilot.env`, save (Ctrl+O, Enter, Ctrl+X), then restart |
| Update to the latest code | `sudo /opt/clippilot/deploy/update.sh` |
| Back up now | `sudo /opt/clippilot/deploy/backup.sh` |
| List / restore backups | `sudo /opt/clippilot/deploy/restore.sh` then `... restore.sh <file>` |
| Accounts | `sudo /opt/clippilot/deploy/manage.sh users` (also `invite`, `disable NAME`, `enable NAME`, `set-password NAME`) |
| Disk space | `df -h /` |

**Updating** first backs up, then fetches the code from GitHub (only if it can
fast-forward, so nothing is thrown away), installs packages, rebuilds the
pages and restarts. If any step fails, it goes back to the previous
version automatically. Jobs that were running continue after the restart.

## Settings worth knowing (`/etc/clippilot/clippilot.env`)

| Setting | Default | Meaning |
|---|---|---|
| `CLIPPILOT_MAX_UPLOAD_MB` | 500 | biggest video file per upload |
| `CLIPPILOT_MAX_VIDEO_MINUTES` | 30 | longest video |
| `CLIPPILOT_STORAGE_QUOTA_GB` | 5 | space per user |
| `CLIPPILOT_DAILY_MINUTES` | 120 | minutes of video each user can analyse per day |
| `CLIPPILOT_WHISPER_MODELS` | tiny,base | transcription models allowed |
| `CLIPPILOT_URL_IMPORT` | admin | who may import YouTube links: `admin`, `everyone` or `off` |
| `CLIPPILOT_BACKUP_REMOTE` | (empty) | off-server backup destination (below) |

Admins aren't limited (except the request rate). The file is readable only
by root, and never goes into Git.

## Backups

Every night at about 03:30 UTC, `backup.sh` saves the **database** (accounts,
projects, clips, everyone's settings), **settings.json**, **brand kits** and
**music** to `/srv/clippilot/backups` (a few MB). Then it unpacks the copy
and checks the database (a restore test). It keeps the newest 14. Results:
`sudo journalctl -u clippilot-backup`.

**Not** included: uploaded videos, exports and working files (too big for
free storage). Users should download their exports. For a one-off full copy
to your PC (it goes to D:), run on your PC:

```powershell
scp -i "D:\CLIP PLOTAI\ssh\clippilot-oracle" -r ubuntu@203.0.113.7:/srv/clippilot/backups "D:\CLIP PLOTAI\server-backups"
```

(The backups folder is root-only. First run
`sudo cp -r /srv/clippilot/backups /home/ubuntu/ && sudo chown -R ubuntu /home/ubuntu/backups`
on the server, and copy `/home/ubuntu/backups` instead.)

**Off-server copy (recommended).** A backup that lives only on the VM is lost
with the VM. Free options, set up once with `sudo rclone config`:
- **Oracle Object Storage** (20 GB free): create a bucket `clippilot-backups`, then an rclone remote of type *Oracle Object Storage*.
- **Cloudflare R2** (10 GB free): an R2 bucket and API token, rclone type *S3 → Cloudflare*.

Then set `CLIPPILOT_BACKUP_REMOTE=remote-name:clippilot-backups` in the
settings file. Remote backups older than 30 days are removed. Test it with
`sudo /opt/clippilot/deploy/backup.sh`.

**Restoring** checks the backup first, asks you to type `yes`, keeps the
current database as `before-restore-*.db` (so you can undo), puts everything
back and restarts.

## Security, already set up

- Only ports 22 (SSH), 80 and 443 are reachable. Caddy redirects 80 to HTTPS.
- The app runs as user `clippilot`, which can write only to `/srv/clippilot/data`; it only listens on 127.0.0.1 (Caddy is in front).
- Sign-up is invite-only. Passwords are stored hashed. Limits and request-rate limits are on.
- Security updates install automatically.
- **Locking down SSH:** Oracle's Ubuntu allows key login only. If `install.sh`
  warned that SSH accepts passwords, run:
  `echo "PasswordAuthentication no" | sudo tee /etc/ssh/sshd_config.d/90-keys-only.conf && sudo systemctl reload ssh`
  (only after checking you can log in with your key).

## Optional extras

- **Your own domain** (~$10/year): point an A record at the IP, then
  `sudo bash /opt/clippilot/deploy/install.sh --site clippilot.example.com`.
- **YouTube link import:** add `--with-deno` to the install command. Expect
  YouTube to refuse many downloads from cloud servers. No cookies or
  sign-in workarounds are used.
- **Assistant titles (local LLM):** `llama-server` isn't packaged for Ubuntu.
  It can be built from llama.cpp's source (free, ~15 min). Without it,
  everything else works and the assistant says it's unavailable. Not covered
  by the install script yet.
- **Copy Whisper models from your PC** instead of downloading them on the
  server: copy `D:\CLIP PLOTAI\ClipPilotData\models\huggingface` to
  `/srv/clippilot/data/models/huggingface` with `scp`, then
  `sudo chown -R clippilot:clippilot /srv/clippilot/data/models`.

## Private repository

If the GitHub repository is private, the server can't download it anonymously.
Make a read-only **deploy key**: on the server run
`sudo ssh-keygen -t ed25519 -f /root/.ssh/clippilot-deploy -N ""`, add
`/root/.ssh/clippilot-deploy.pub` under GitHub → repository → Settings →
Deploy keys (read-only). Then install with
`--repo git@github.com:smiler36000/smiler36000.git` after adding to `/root/.ssh/config`:

```
Host github.com
    IdentityFile /root/.ssh/clippilot-deploy
```

and copy `install.sh` to the server with `scp` instead of `curl`.

## When something goes wrong

| Symptom | Check |
|---|---|
| Site doesn't load at all | Security List rules for 80/443 (Part 2 step 4); `sudo systemctl status caddy` |
| Certificate error | the `--site` address must match the IP exactly; `sudo journalctl -u caddy -n 50` |
| "Server unavailable" banner | `sudo systemctl status clippilot`, then `sudo journalctl -u clippilot -n 100` |
| Upload refused | the message says which limit; change it in the settings file |
| Disk full | `df -h /`; old working files are cleaned automatically, exports aren't. Users can delete projects |
| Update failed | it rolled back. Run it again to see the error, or check `git -C /opt/clippilot status` |
