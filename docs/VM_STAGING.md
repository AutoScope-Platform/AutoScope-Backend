# Staging on the Azure virtual machine

Staging runs on one virtual machine the client already pays for: `autoscope-dev-vm` in the
resource group `autoscope-dev` (Ubuntu 24.04, size B2s, East US, fixed public IP). Everything
runs on it in Docker:

| Container | What it is |
| --- | --- |
| `caddy` | HTTPS in front of the API, with a free certificate that renews itself |
| `api` | The REST API and WebSockets (runs database migrations when it starts) |
| `worker` | Background jobs and the scheduler (SMS, e-mail, push, escrow release) |
| `db` | PostgreSQL 16 with PostGIS |
| `redis` | Queue, rate limits and live events |

The address is `https://<ip-with-dashes>.sslip.io`: sslip.io turns the fixed IP into a host
name so HTTPS works without buying a domain. Swap in `api-staging.<domain>` later by setting
`SITE_ADDRESS` (see "Using a real domain").

Production is meant for Azure Container Apps (docs/AZURE.md); this VM is staging only.

## Every day: the VM switches off at 11pm

To save cost, Azure switches the VM off at **11pm (West Africa time)**. While it is off, the API
is offline. To switch it on:

- **Portal:** portal.azure.com → **Virtual machines** → **autoscope-dev-vm** → **Start**.
- **Or from a computer with the Azure CLI:** `az vm start -g autoscope-dev -n autoscope-dev-vm`

About 1–2 minutes later the API answers again. Nothing else is needed: every container restarts
by itself, and the data (database, uploads) is kept on the VM's disk.

To change or remove the nightly shutdown: VM → **Auto-shutdown** (left menu).

## Deploying an update

From the repo root on a computer signed in to Azure (`az login`), with the change merged into
`develop` and checked out:

```bash
bash scripts/vm_deploy.sh
```

It switches the VM on if needed, uploads the **committed** code, rebuilds and restarts, and
waits until `/health/ready` answers. Uncommitted changes are not deployed.

The first run did the one-off setup: a `deploy` login on the VM for this computer's SSH key
(`~/.ssh/autoscope_vm`; the VM's own `azureuser` login is untouched), Docker, and the secrets.
Another computer runs the same command and gets its own key the same way.

## Automatic deploys (GitHub Actions)

Every push to `develop` runs the CI checks and then deploys to the VM
(`.github/workflows/deploy-vm.yml`, which runs `scripts/vm_ci_deploy.sh`): it uploads the commit
over SSH, rebuilds, restarts and waits for `/health/ready`. If the new version does not become
healthy, the previous code and image are put back (migrations already applied are not undone).
The workflow also has a **Run workflow** button. `scripts/vm_deploy.sh` still works by hand.

One-time setup, on a computer that can already deploy by hand (`az login` done, `~/.ssh/autoscope_vm`
exists) and has the GitHub CLI signed in with admin rights on the repository (`gh auth login`):

```bash
bash scripts/setup_ci_deploy.sh
```

It makes a key used only by CI, authorises it on the VM, pins the VM's host key, and stores the
key and settings in GitHub (environment `staging`: secrets `VM_SSH_KEY`, `VM_KNOWN_HOSTS`,
variable `VM_HOST`; repository variable `VM_DEPLOY_ENABLED=true`). It also warns if port 22 is
not open to GitHub's runners (their addresses change, so it must be open to the internet with
key login only, or use a self-hosted runner). Run it again any time to rotate the CI key.
Optional variable `VM_SITE` sets the API host name when it is not `<ip-with-dashes>.sslip.io`.

The VM switches off at 11pm, so a deploy after that fails at "Reaching the VM": start the VM,
then re-run the workflow from the Actions tab.

## Where things are on the VM

| Path | What |
| --- | --- |
| `/opt/autoscope/code` | The deployed code (`DEPLOYED_VERSION` holds the commit) |
| `/opt/autoscope/.env` | Settings and secrets (database password, JWT secret, driver switches). Readable by the deploy user only. Never commit it |

Docker volumes hold the database (`pgdata`), uploads, Redis data and the HTTPS certificates.

## Looking at it

```bash
ssh -i ~/.ssh/autoscope_vm deploy@<ip>
cd /opt/autoscope/code/deploy/vm
docker compose ps                  # what is running
docker compose logs -f api         # API log (Ctrl+C to stop)
docker compose logs --tail 100 worker
docker compose restart api         # restart one service
```

## Switching on real services (Paystack, Termii, Youverify, Firebase)

Edit `/opt/autoscope/.env` on the VM: change the driver (e.g. `PAYMENT_DRIVER=paystack`) and add
its keys (see docs/INTEGRATIONS.md for each one's variables), then
`docker compose up -d` in `/opt/autoscope/code/deploy/vm`. Keys go **only** in that file.

## Using a real domain

Point a DNS `A` record (e.g. `api-staging.autoscope.ng`) at the VM's IP, then deploy with
`SITE_ADDRESS=api-staging.autoscope.ng bash scripts/vm_deploy.sh`. Caddy fetches the certificate
itself. Add the new address to the app and to `CORS_ORIGINS` if the admin dashboard calls it.

## Backups

Every night at **10:30pm (West Africa time)**, before the 11pm shutdown, the VM backs up the
database and the uploaded files (`deploy/vm/backup.sh`, run by the `autoscope-backup` systemd
timer that `scripts/vm_deploy.sh` installs). If the VM was off at 10:30pm, the backup runs as
soon as it is switched on. Each backup is checked as readable before it is kept, and the newest
**7** are kept.

| Path on the VM | What |
| --- | --- |
| `/opt/autoscope/backups/<date>_<time>/db.dump` | The whole database (`pg_dump` custom format) |
| `/opt/autoscope/backups/<date>_<time>/uploads.tar.gz` | The uploaded files |
| `/opt/autoscope/backup.log` | What each run did |

The backups sit on the VM's own disk: they cover mistakes and bad data, not losing the VM
itself. Production gets managed backups (docs/AZURE.md).

```bash
bash /opt/autoscope/code/deploy/vm/backup.sh      # back up now
systemctl list-timers autoscope-backup.timer       # when the next one runs
tail /opt/autoscope/backup.log                     # recent runs
```

**Restoring** (replaces everything in staging with the backup; in `/opt/autoscope/code/deploy/vm`):

```bash
B=/opt/autoscope/backups/2026-11-24_2230              # the backup to restore
docker compose stop api worker
docker compose exec -T db psql -U autoscope -d postgres \
  -c "drop database autoscope with (force)" -c "create database autoscope"
docker compose exec -T db pg_restore -U autoscope -d autoscope --no-owner < $B/db.dump
docker compose run --rm -T --no-deps -u root api sh -c \
  'rm -rf /data/uploads/* && tar -xzf - -C /data/uploads && chown -R app:app /data/uploads' < $B/uploads.tar.gz
docker compose start api worker
```

To try a backup without touching staging, restore `db.dump` into a scratch database
(`create database restore_test`, `pg_restore -d restore_test ...`, then drop it): this was
done when backups were set up, and every table came back with the same row count.

## Demo data

Loaded with `SEED=1 bash scripts/vm_deploy.sh` (it runs `python -m app.seed` in the api
container; about a minute). Demo logins: see docs/MOBILE_API_GUIDE.md (password `AutoScope#2026`,
code `123456`). Every demo address is on `demo.ng` or `autoscope.ng`, so sign-in codes stay
fixed even when real e-mail is switched on.

**What it builds** (Lagos, plus a few in Abuja and Port Harcourt):

- 25 dealers, parts sellers, mechanics (two of them vulcanizers), tow companies and insurers, with logos, bank
  accounts, delivery fees, working hours and tow trucks online; one parts seller still waits
  for KYC review.
- About 99 listings. Most vehicles and services have real, freely licensed photos (credited in `app/seed_assets/CREDITS.md`);
  most parts and about 30 listings in all show the app's placeholder, because no matching
  free photo was found:
  ~29 vehicles (some reserved or sold, two pending review, one with a deliberate "WhatsApp me"
  fraud warning), 41 parts with fitments and stock, 20 mechanic services (4 of them tyre repair, category `vulcanizer`), 8 insurance products.
- 8 customers with garages and service history, and a few weeks of history in every state:
  vehicle sales and offers, parts orders (pending to delivered, one cancelled), bookings
  (requested, quoted, confirmed, in progress, completed, declined), tows (searching, en route,
  in transit, completed, one SOS), insurance applications, active and expired policies, claims
  in every state, part requests with quotes, chats, reviews, a dispute, payouts and
  notifications. `kunle@demo.ng` is the richest customer account.

Running it again adds nothing (each step leaves a marker). It never deletes anything and
refuses to run when `ENV=production`. It sends no SMS, e-mail or push and charges nobody,
whatever drivers are configured. Run it on a quiet server: it moves the timestamps of rows
written during the run back in time, so the history reads "delivered 12 days ago".

**Start over with only the demo data** (**deletes every account and record on staging**):

```bash
# On the VM (ssh in): remove the database, Redis and uploaded files
cd /opt/autoscope/code/deploy/vm && docker compose down -v
# Then from your computer, in the repo root, as for any deploy:
SEED=1 bash scripts/vm_deploy.sh
```

`/opt/autoscope/.env` (secrets and driver settings) is not touched by `down -v`.

## If something is wrong

| Problem | What to do |
| --- | --- |
| The API doesn't answer | Is the VM on? (portal). Then `docker compose ps` on the VM |
| `/health/ready` says the database or Redis is down | `docker compose logs db` / `redis`, then `docker compose restart db` |
| HTTPS certificate errors | `docker compose logs caddy`: ports 80 and 443 must be open on the VM's network security group |
| The disk is full | `docker system prune -f` on the VM removes old images |
