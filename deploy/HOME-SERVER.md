# Hosting ReturnIt on a home machine (Cloudflare Tunnel)

How to run the production stack on a machine without a public IP address (a laptop or mini PC at home), reachable at
`api.`, `auth.`, `dl.` and `files.` of your own domain through a Cloudflare Tunnel, and how to move an existing server
there. Everything else (backups, releases, Keycloak, the APK page) works as described in [README.md](README.md).

```
phone ──https──> Cloudflare ──tunnel (outgoing from home)──> cloudflared ──> Caddy :8081-8084 ──> web / keycloak / minio
```

Nothing on the home machine listens on the internet: `cloudflared` makes an outgoing connection, so no router port has to
be opened and it works behind carrier-grade NAT. Cloudflare terminates HTTPS, so it can technically read the traffic
(with Caddy on a public server, only your server can).

Files involved:

| File | Purpose |
|---|---|
| `docker-compose.tunnel.yml` | adds `cloudflared`, takes Caddy off ports 80/443 and gives it `Caddyfile.tunnel` |
| `Caddyfile.tunnel` | the same sites and rules as `Caddyfile`, on plain-HTTP ports 8081 (api), 8082 (auth), 8083 (dl), 8084 (files), 8085 (bare domain and www, redirect to dl) |
| `docker-compose.staging.yml` | keeps the worker stopped during a rehearsal, so nobody is reminded twice |
| `restore-receipts.sh` | puts the receipt files from a `receipts-*.tar.enc` archive back into MinIO |

`COMPOSE_OVERLAY` in `.env.prod` lists the extra compose files (separated by spaces, in quotes); `./up.sh` and every
other script pick it up.

## 1. The machine

- Ubuntu with Docker and the compose plugin (`docker compose version` 2.24 or newer), the user in the `docker` group.
- Room for the stack: about 2 GB of RAM in use (ClamAV about 1 GB, Keycloak about 600 MB, MinIO about 250 MB) and
  10 GB of disk plus the receipts.
- It must keep running unattended:
  - `sudo systemctl enable docker` (containers come back after a reboot; they all have `restart: unless-stopped`)
  - closing the lid must not suspend it: in `/etc/systemd/logind.conf` set `HandleLidSwitch=ignore` and
    `HandleLidSwitchExternalPower=ignore`, then `sudo systemctl restart systemd-logind`
  - no automatic suspend: `sudo systemctl mask sleep.target suspend.target hibernate.target hybrid-sleep.target`
  - if the BIOS has "power on after AC loss", turn it on
- Tailscale (or another VPN) for administration: SSH and the Keycloak console (`ssh -L 8180:localhost:8180 <machine>`).

## 2. The domain and the tunnel (Cloudflare dashboard)

1. Add the domain to Cloudflare (Free plan) and change the nameservers at the registrar to the two Cloudflare gives.
   Wait until the domain shows **Active**. Turn on two-factor login at the registrar and at Cloudflare, and automatic
   renewal of the domain: whoever controls the domain controls the app.
1. **Zero Trust > Networks > Tunnels > Create a tunnel**, type Cloudflared, name `returnit`. Copy only the token from
   the install command (do not run that command; the container below runs the connector).
3. In the tunnel, add four **public hostnames** (Cloudflare creates the DNS records):

   | Hostname | Service |
   |---|---|
   | `api.<domain>` | `http://caddy:8081` |
   | `auth.<domain>` | `http://caddy:8082` |
   | `dl.<domain>` | `http://caddy:8083` |
   | `files.<domain>` | `http://caddy:8084` |
   | `<domain>` and `www.<domain>` | `http://caddy:8085` (redirects everything to `dl.<domain>` until there is a home page) |

3. **Caching > Configuration > Browser Cache TTL: Respect Existing Headers.** The default (4 hours) replaces the
   `no-cache` Caddy sends on the download page and `returnit-latest.apk`, so phones that downloaded the previous
   release install it again. After publishing a release, **Purge Everything** once.
5. If "Sign in with Google" is on: in the Google Cloud console add
   `https://auth.<domain>/realms/returnit/broker/google/endpoint` to the OAuth client's redirect URIs and the domain to
   the consent screen's authorised domains.

## 3. The settings (`deploy/.env.prod`)

Moving a server: copy the old `.env.prod` as it is (it holds `BACKUP_PASSPHRASE`, needed to open the backups, and
`KEYCLOAK_WORKER_SECRET`, which is stored in the Keycloak database you restore), without printing it:

```bash
ssh old 'cat ~/returnit/deploy/.env.prod' | ssh new 'umask 077; cat > ~/returnit/deploy/.env.prod'
```

Copy the FCM key the same way to the path in `FCM_KEY_FILE` and give it to the containers' user:
`docker run --rm -v $HOME/secrets:/s alpine:3.20 chown 65532 /s/fcm.json` (mode 400).

Then change on the new machine:

```bash
DOMAIN=<domain>
COMPOSE_OVERLAY='docker-compose.tunnel.yml docker-compose.staging.yml'   # rehearsal; at cutover only the tunnel file
CLOUDFLARE_TUNNEL_TOKEN=<token from step 2>
```

and remove `BACKUP_PULLED_BY` if the old server had it (this machine is no longer the one that pulls; see step 7).

E-mail: if the mail service only accepts known IP addresses (Brevo: Security > Authorised IPs), turn that off; a home
connection's address changes. With your own domain, authenticate it at the mail service (SPF/DKIM/DMARC records in
Cloudflare) and send from it (`SMTP_FROM=noreply@<domain>`), then run `./sync-keycloak-mail.sh`. Changing any `SMTP_`
line recreates the Keycloak container: logins fail for about a minute while it starts.
A fresh server instead: `./init.sh`, then set the three lines above.

Also copy `deploy/updates/` (APKs and the download page) and `deploy/.release/env` (the pinned app image) from the old
server: `ssh old 'tar -C ~/returnit/deploy -cf - updates .release' | ssh new 'tar -C ~/returnit/deploy -xf -'`.

## 4. Rehearsal (old server still live)

With `docker-compose.staging.yml` in `COMPOSE_OVERLAY` the worker does not start, so no reminders, e-mails or push
notifications go out from here.

```bash
cd ~/returnit/deploy
./restore.sh --app <backups>/returnit-<time>.dump.enc --keycloak <backups>/keycloak-<time>.dump.enc --yes
./restore-receipts.sh <backups>/receipts-<time>.tar.enc --yes
./publish-apk.sh page            # rebuilds the download page for the new DOMAIN (latest.json's download
                                 # address follows at the next ./publish-apk.sh publish, see step 5)
./up.sh ps                       # everything healthy (worker absent)
```

Check from outside your home network (phone on mobile data):

- `https://api.<domain>/health/ready` answers
- `https://auth.<domain>/realms/returnit/.well-known/openid-configuration` shows `"issuer": "https://auth.<domain>/realms/returnit"`
- `https://auth.<domain>/admin` is 404
- `https://dl.<domain>/` and `/id` show the page, the APK downloads, `/.well-known/assetlinks.json` answers
- an app build pointed at the new domain can log in (e-mail and Google), see purchases, open a receipt (signed
  `files.` link) and upload one
- `free -m` leaves room; `docker stats --no-stream` per container

Data written during the rehearsal is thrown away at cutover.

## 5. The app

The app has the addresses built in, so it needs a release for the new domain
(ReturnitMobile: `src/lib/auth.ts`, `src/lib/buckets.ts`, and the invite link host in `app.json`).
Logins made on the old domain are not valid on the new one: everyone signs in once more.
Publish it on the new machine first (`./publish-apk.sh publish <version> <apk>`, which also points `latest.json` at
`https://dl.<domain>/`), then on the **old** server with `--min <version>`, so the installed apps are told to update
and land on the new server.

## 6. Cutover

1. Announce a short pause. On the old server: `./publish-apk.sh maintenance on`, then `./up.sh stop worker`
   (the API stays up only to answer "maintenance" and the minimum version).
2. On the old server: `./backup.sh` (a final dump and receipts archive) and copy the new files to the new machine.
3. On the new machine: restore them as in step 4, then set `COMPOSE_OVERLAY=docker-compose.tunnel.yml` (without the
   staging file) and `./up.sh up -d` (the worker starts now). Run the checks of step 4 again.
4. On the old server: `./publish-apk.sh maintenance off` and `./publish-apk.sh min <new version>`: old apps are now
   locked until they install the new release, which talks to the new server. Keep the old server running (worker
   stopped) for as long as you can afford, so late updaters are still told where to go.

Rollback until step 3 is finished: `./publish-apk.sh maintenance off` and `./up.sh up -d` on the old server; its data
was not changed.

## 7. Backups and monitoring on the new machine

- Cron as on the old server (`crontab -e`; the machine's clock zone applies, Azure runs in UTC):
  `0 2 * * * $HOME/returnit/deploy/backup.sh >> $HOME/backup.log 2>&1` and
  `*/5 * * * * $HOME/returnit/deploy/monitor.sh --quiet >> $HOME/monitor.log 2>&1`.
- The backups must leave the house: set `BACKUP_RCLONE_CONF` and `BACKUP_RCLONE_DEST` to an rclone remote (an
  encrypted `crypt` remote over Google Drive, Backblaze B2, ...). The files are already encrypted with
  `BACKUP_PASSPHRASE`; keep that passphrase and a copy of `.env.prod` somewhere other than this machine.
- Prove a restore now and then, as in step 4, on another machine.

## 8. Updating the home server

GitHub cannot reach a machine at home, so the CI deploy job is switched off (it runs only while the repository variable
`DEPLOY_ENABLED` is `true`; leave it unset, or a merge would restart the old server). CI still tests every push to
`main` and publishes the image. After a merge, take the digest from that run's publish job log (the line `published ghcr.io/lildwagz/returnit@sha256:...`) and
roll the home server by hand:

```bash
cd ~/returnit/deploy
./release.sh ghcr.io/lildwagz/returnit@sha256:<64 hex> <40-hex commit of main>
```

It fast-forwards the checkout, runs the migrations, rolls web and worker, and rolls back if they do not come up healthy.
A change to `Caddyfile.tunnel` alone needs only `git pull` and
`./up.sh exec -T caddy caddy reload --config /etc/caddy/Caddyfile`.

## 9. Logs

Containers log to the system journal (`logging: driver: journald` in the compose files), so retention is by age and
survives a container being recreated. Set it once on the machine (as root):

```
# /etc/systemd/journald.conf.d/20-returnit-retention.conf
[Journal]
Storage=persistent
MaxRetentionSec=7day
SystemMaxUse=1G
```

then `systemctl restart systemd-journald`. Logs older than 7 days are deleted, which is what the privacy policy promises.
Read them as before with `./up.sh logs -f web`, or `journalctl CONTAINER_TAG=returnit-prod-web-1 --since today`.
Keep `LOG_SQL`, `LOG_REDIS` and `LOG_REQUEST_BODY` off in `.env.prod`; switch one on only for a short debugging session.

## 10. Monitoring (Grafana at `monitor.<DOMAIN>`)

Optional. `docker-compose.monitoring.yml` adds Prometheus (15 days, at most 2 GB) and Grafana with its dashboards in one folder
per product and one for the machine they share (Dashboards > Server, ReturnIt, Fome):

| Dashboard | For | Shows |
|---|---|---|
| Server | devops | the laptop (CPU, memory, swap, disk, load, network, ping, temperatures, battery) and every container of both products: CPU, memory, health, restarts, OOM kills |
| ReturnIt overview | support, first look | public sites up/down, uptime, 5xx share, overdue reminders, failing jobs, unhealthy containers, response time, traffic, collectors |
| ReturnIt traffic | devops, support | requests, status codes, 4xx/5xx share, latency p50/p95, bytes per site (api, auth, dl, files, monitor) |
| ReturnIt uptime | support | every probe up/down, uptime 24 h and 7 days, response time, HTTP status, DNS, ping, certificate days |
| ReturnIt data stores | devops | Postgres (size, connections, transactions, cache hits, deadlocks), Redis (memory, clients, keys), MinIO (files, space, S3 errors) |

Collectors: node_exporter (host network, bridge address only), cAdvisor (container cgroups) with container-info (names,
restarts, health from `docker inspect`), Caddy's own metrics per named server (private port 9180), the
blackbox exporter (probes every minute), postgres and redis exporters, MinIO's metrics and the worker's `/metrics`.
Together about 0.6 to 0.9 GB of memory (each has a hard limit). Alerts still come from `monitor.sh`. The dashboards
are generated by `monitoring/build_dashboards.py`: edit it, run it, commit the JSON, recreate Grafana. Keycloak's own
metrics are not collected (turning them on restarts Keycloak); its availability is probed instead.

**Fome** (the other app on this machine, compose project `keuangan`) shares this stack: Alloy sends the logs of its
app, backup and tunnel containers to Loki (15 days, not its database log). Grafana's **Fome** folder (not ReturnIt)
has an overview (uptime of the API and fome.site, backup copies, requests and speed per route, tunnel, problems) and a log
explorer with filters. and `monitor.sh` mails when the Fome API or website does not answer, its backup is older than 26 hours, or its log shows
many 5xx or refused requests. Loki and Alloy add at most 0.6 GB of memory.

1. **Tunnel hostname** (Zero Trust > Networks > Tunnels > the tunnel > Public hostname > Add):
   `monitor.<DOMAIN>` -> `HTTP` `caddy:8086`.
2. **Settings** in `deploy/.env.prod`:
   ```
   COMPOSE_OVERLAY='docker-compose.tunnel.yml docker-compose.monitoring.yml'
   GRAFANA_ADMIN_PASSWORD=...        # openssl rand -base64 24; keep it in the password manager
   ```
3. **Firewall, once**: node_exporter listens on the compose bridge (172.30.0.1:9100) so Prometheus can read it; ufw
   blocks that unless allowed (only from the compose network, nothing from outside):
   ```
   sudo ufw allow proto tcp from 172.30.0.0/24 to 172.30.0.1 port 9100 comment 'Prometheus to node_exporter'
   ```
4. **Check the Caddy config before restarting Caddy** (a mistake there would take every site down):
   ```
   docker run --rm -e DOMAIN=returnit.online      -v "$PWD/Caddyfile.tunnel:/etc/caddy/Caddyfile:ro"      -v "$PWD/monitoring/monitor.caddy:/etc/caddy/sites/monitor.caddy:ro"      -v "$PWD/monitoring/caddy-metrics.caddy:/etc/caddy/sites/caddy-metrics.caddy:ro"      caddy:2-alpine caddy validate --config /etc/caddy/Caddyfile --adapter caddyfile
   ```
   It must end with `Valid configuration`.
5. **Start it** (MinIO restarts for a few seconds to turn on its metrics; Caddy is recreated to read the new files):
   ```
   ./up.sh up -d
   ./up.sh up -d --force-recreate caddy
   ./up.sh ps
   ```
6. Open `https://monitor.<DOMAIN>` and sign in to Grafana as `admin`; start with **ReturnIt overview**. The last row,
   "Collectors", must show every source UP. Forgot the admin password?
   `docker exec returnit-prod-grafana-1 grafana cli admin reset-admin-password '<new>'`.

Only Grafana is published. Grafana sends nothing out (usage reports, update checks and the news feed are off). The page
is public and protected by Grafana's login, which locks an account for a while after repeated wrong passwords; keep
the admin password long and random. For stronger protection put Cloudflare Access in front (Zero Trust > Access >
Applications, self-hosted, `monitor.<DOMAIN>`, allow your e-mail). The probes run from this machine, so they cannot
report the machine itself being off: keep an outside check (UptimeRobot) on `https://api.<DOMAIN>/health/ready`. To
remove the stack: take the file out of `COMPOSE_OVERLAY`, run `./up.sh up -d --remove-orphans`, delete the ufw rule
and the hostname in Cloudflare.

**Fome bisnis** (dashboard in the Fome folder) lists Fome's users with name, e-mail, sign-up, last use and subscription
state. That is personal data: keep the admin password to yourself and put Cloudflare Access in front of the page (see
above). Grafana reads it from Fome's database as `keuangan_statistik`, a role that sees only the views in schema
`statistik`. Needs Fome server 0.7.3 or later. Once, on the server (the password is never shown):
```
PW=$(openssl rand -hex 24)
echo "ALTER ROLE keuangan_statistik LOGIN PASSWORD '$PW' CONNECTION LIMIT 5; ALTER ROLE keuangan_statistik SET default_transaction_read_only = on; ALTER ROLE keuangan_statistik SET statement_timeout = '10s';" \
  | docker exec -i keuangan-db-1 psql -v ON_ERROR_STOP=1 -U keuangan_owner -d keuangan
echo "FOME_STATS_DB_PASSWORD=$PW" >> .env.prod && unset PW
./up.sh up -d grafana
```
Grafana joins the `keuangan_data` network, so the monitoring overlay only starts while Fome's stack exists.
