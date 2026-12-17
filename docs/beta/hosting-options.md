# Beta hosting: provider comparison and owner provisioning checklist

**Prices are indicative and unverified.** They come from third-party pages found on 2026-12-12 and must be
checked on each provider's own site before buying. Nothing has been purchased or registered.

## Sizing (measured in the rehearsal; load test with real users is still M7)
Measured on the disposable Ubuntu 24.04 VM (2 vCPU, 4 GiB, **arm64**, Docker 29.5.2, Caddy 2.11.9, PostgreSQL 18.7, Atlas
`a746107` local build) with 2 synthetic accounts and a handful of rows. Idle numbers are steady state; "light load" is 330
requests (300 authenticated reads, 20 photo reads, 10 sign-ins with Argon2id) at 4 in parallel, finished in 4.7 s with 330 of 330
succeeding.

| Component | Idle memory | Peak memory under light load | Peak CPU under light load | Limit configured |
|---|---|---|---|---|
| beanlog (FastAPI, 1 worker) | 86 MiB | 164 MiB | 46% of one core | 384 MiB, 1.0 CPU |
| beanlog-pg (PostgreSQL 18, shared_buffers 128 MB) | 59 MiB | 70 MiB | 13% | 512 MiB, 1.0 CPU |
| atlas-proxy (nginx) | 4 MiB | 4 MiB | 1% | 256 MiB (Atlas default) |
| Caddy (host) | 12 MiB | n/m | n/m | 192 MiB (systemd) |
| atlas-controller (host) | 3 MiB | n/m | n/m | 128 MiB (systemd) |
| Sum of the stack | about 165 MiB | about 250 MiB | | |
n/m = not measured separately. The VM's whole `used` memory was about 760 MiB, which includes the Linux kernel, Docker,
containerd, the Colima agents and another test container, so it is **not** the stack's footprint.

Disk: BeanLog image 305 MB on disk (65 MB compressed content), PostgreSQL image 440 MB, nginx 102 MB; PostgreSQL volume 109 MB
with the schema and no data; an encrypted backup of the rehearsal data was 348 KB (it grows with photos). A cold image build took
about 12 minutes on 2 vCPUs but included a roughly 8-minute stall caused by a firewall/DNS fault that the rehearsal found (see the
runbook troubleshooting table); a warm rebuild took 1-2 minutes. Photos are capped at 10 MB each and 10 per coffee.

**Conclusion (Proposed):** the stack needs roughly 250 MiB at peak for 3-5 people, so a **2 vCPU / 2 GB / 40 GB** plan is enough
for the beta with headroom for the OS, `apt` and Docker builds (add 1-2 GB swap, or build the image off the server). A 4 GB plan
is comfortable and avoids thinking about it; buy 2 GB first only if you are happy to resize. These are **arm64 numbers on a
shared VM**; repeat `rehearsal/guest.sh measure` (or `docker stats`) on the real amd64 server before trusting them.

## Singapore options (2 vCPU / 4 GB shared)
| Provider | Indicative price | Notes |
|---|---|---|
| DigitalOcean (SGP1) | about US$24 / month | Basic droplet; simple firewall and snapshots |
| Linode / Akamai (Singapore) | about US$24 / month | |
| Vultr (Singapore, High Frequency) | about US$24 / month | |
| Hetzner (Singapore, CPX22) | about EUR 26 / month (third-party review; prices changed in 2026) | the cheaper CX/CAX plans are EU only |
Sources checked: [Hetzner Singapore](https://www.hetzner.com/cloud-singapore/), [Bitdoze Hetzner review](https://www.bitdoze.com/hetzner-cloud-review/),
[DigitalOcean pricing](https://digitalocean.com/pricing/droplets), [Valebyte Singapore comparison](https://valebyte.com/en/blog/singapore-vps-vultr-vs-linode-vs-valebyte/).
**Recommendation (Proposed):** any of the four is fine; choose the one you can pay for and recover access to
without effort. Budget about **US$25 / month** plus a domain (about US$10-15 / year) and, optionally, off-server
backup storage (a few dollars a month). Apple Developer Program: US$99 / year (check Apple's page).

## What the owner provisions (nothing is done without your approval)
1. **Server:** Ubuntu 24.04 LTS, 2 vCPU, 4 GB RAM, 40+ GB disk, in Singapore, IPv4. Add your SSH public key.
2. **Domain:** one name you control (for example `beta.<yourdomain>`); an A record to the server's IPv4 address.
3. **Provider firewall:** inbound 22 (SSH, ideally your own IP only), 80 and 443; everything else closed.
4. **Off-server backup target:** a second machine reachable by ssh (rsync) that is not the server, plus an `age` key pair made on your own
   machine (`age-keygen`); only the public key is placed on the server.
5. **E-mail:** none needed for the beta (operator-assisted recovery). Do not connect a paid mailer yet.
6. **Apple:** Developer Program membership, an App Store Connect app record for the beta bundle id,
   TestFlight external-testing review contact details, and a published privacy policy URL.

## What was delivered for it (`deploy/beta/`, rehearsed; see the "Rehearsal" section below)
Install script, Atlas controller unit, Caddy ingress, firewall and metadata-egress rule, secret files and private CA,
PostgreSQL bootstrap, gated deploy and rollback, encrypted backups with an off-server hook, restore drill, health monitor,
operator commands, runbook and incident response. Missing owner inputs: server, domain, backup target, the age key pair
(made on your own machine), an alert channel if you want one.

## Cost range (UNVERIFIED: no provider page was opened for this task)
| Item | Indicative | Status |
|---|---|---|
| 2 vCPU / 4 GB Singapore VPS | about US$24 / month (table above, third-party pages of 2026-12-12) | UNVERIFIED |
| 2 vCPU / 2 GB plan of the same providers | **not checked**; expected below the 4 GB figure | UNVERIFIED, placeholder |
| Domain | about US$10-15 / year | UNVERIFIED |
| Off-server backup storage | a few US$ / month, or a second machine you already own (the backup set is under 1 GB at first) | UNVERIFIED |
| TLS certificates | free (Let's Encrypt through Caddy) | provider terms not rechecked |
| Monitoring | free (systemd timer + optional ntfy.sh); no paid service | n/a |
| Apple Developer Program | US$99 / year | check Apple's page |
Planning range for the server side: **about US$15-30 per month plus the domain**, to be replaced by the real quote before buying.

## Rehearsal (what was actually run, and what was not)
Host: the Colima `atlas-test` VM (Ubuntu 24.04.4, 2 vCPU, 4 GiB, arm64), the only daemon labelled `atlas.test.disposable=true`.
Docker Desktop, the Mac Atlas controller, the personal alpha volumes, Tailscale and the backups were never touched. Names were
local-only (`beanlog.beta.localhost`, Caddy's internal CA), so **real ACME, DNS and a publicly trusted certificate are
unverified**. The final clean run executed `rehearsal/guest.sh all` from a freshly cleaned VM: **158 checks passed, 0 failed** on the head after the independent review (run 3: 157 in the full run plus the UDP-audit check re-run alone after a harness bug fix; adds failed-deploy records, rollback of a rollback, backups under concurrent writes, retention, locking, secret rotation and configuration guards)
(about 7 minutes with warm image caches; run 2 after the backend review fixes added forward migration of a restored backup, a fresh install to head, oversized-body 413 checks through Caddy, feedback export/purge and the runtime_env scrub check). Highlights (evidence = the check names printed by that script):

| Area | What was proved |
|---|---|
| Install | `install.sh` twice (idempotent); Docker 29 accepted; controller on `127.0.0.1:9000` answers 401 without the token and 200 with it; ufw active, `DOCKER-USER` rule present |
| Ingress | HTTPS readiness with the certificate verified against the CA; one HSTS header (no duplicate from the app), nosniff, frame deny; `http://` answers 308 to `https://`; an unknown SNI gets nothing; 8080, 9000, 8012 and 5432 refused on the VM's non-loopback address |
| Spoofing (A-1, A-2, S-5) | 6 sign-in failures each with a different spoofed header all counted against the single real client address; no counter existed for any spoofed value; an echo upstream behind the same Caddyfile received `X-Forwarded-For` = the real peer and `X-Forwarded-Proto: https`, and none of the client's `X-Real-IP`, `Forwarded`, `X-Forwarded-Host/Port` |
| Secrets (A-3) | none of the four database passwords appears in `docker inspect` of the app, PostgreSQL or the proxy; the Atlas spec holds only a `*_FILE` path; no migration/maintenance variable in the serving process |
| PostgreSQL (DB-1, 5, 6) | no published port; verify-full works, a wrong host name fails, plaintext is rejected, a wrong password is rejected, the runtime role cannot create a table, owner/runtime/maintenance separated with connection limits 5/20/5; stop timeout 60 s; read-only root filesystem |
| Egress (A-9) | a container's request to 169.254.169.254 is refused at once through `DOCKER-USER` |
| Backup (DB-2) | encrypted dump and files, off-server copy (rsync to a second directory; **not** a real ssh link), checksums verified without the key, wrong key cannot decrypt, no private key on the host |
| Restore drill | scratch database and volume: all 39 table counts equal the recorded counts, same schema revision, photo digest equal, `pg_post_restore --check` passed, scratch objects removed |
| Disaster | backup, then app, database, volumes **and secrets** destroyed, fresh `pg-init.sh`, `restore.sh live`, `deploy.sh`: users 2/2, coffees 4/4, bags 4/4 identical, photo files byte-identical, both accounts sign in with their old passwords, every old session revoked |
| Deploy and rollback (A-7) | redeploy of a second image kept all data; code-only rollback worked; after a **real schema change** (b3e8a5c1d7f9 to c9f4a7d2e6b1; earlier 9e4b7a2d6c15 to b3e8a5c1d7f9) the pre-migration backup gate ran, a code-only rollback was refused, `rollback.sh --restore` returned the schema and data to the backup and a later redeploy migrated forward again |
| Operator commands | bound and unbound invites, revoke, lockout and unlock, operator recovery token redeemed once (204, reuse 403), hidden-prompt password reset, export (mode 0700 with photos), PostgreSQL account deletion (15 rows and the photo; other accounts untouched) |
| Failed deploys and rollback chains | a gate failure and a post-migration failure are both written to `releases.log` as FAILED with the gate backup and schema before>after; rollback uses the last line; N fails, `--restore` returns to N-1 with the later write gone; rollback of a rollback goes forward again with the data from just before, then back once more |
| Backups under writes, retention, locks | counts and dump from one snapshot: 3 drills passed while a writer inserted every 30 ms (recorded counts below the live counts each time); 59 synthetic daily backups thinned to 11, labelled ones untouched; deploy, rollback and interactive backup refused while the lock was held, the timer-style backup waited and then ran |
| Secret rotation | `secrets.sh rotate app/maint/owner`: the old password is refused, the app and operator tools work with the new ones |
| Resilience | SIGKILL of the app and PostgreSQL processes: both restarted by Docker and the site was ready again unattended; controller and Caddy restarts clean |

Not verified (owner and first-real-server work): real certificates and renewal; DNS; a whole-VM reboot and whole-daemon restart
(the daemon was shared with other test work, so only the install-time restart was done); amd64 binaries and images; a 2 GB plan;
off-server backup over a real ssh link and its retention; an external port scan from the internet; concurrency with real users;
behaviour of Atlas `a746107` beyond the paths used here (it is an unreleased local build, A-10). One side effect to disclose: the
installer's first run changed `/etc/docker/daemon.json` (log rotation) and restarted that VM's Docker daemon once, which stopped
another agent's throwaway PostgreSQL test container.

