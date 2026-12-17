# Closed beta: incident response

For the single operator of the beta (3-5 friends). Commands assume you are root on the server and
`B=/opt/beanlog/deploy/beta`. Everything here was written for the rehearsed host package
(`docs/beta/operator-runbook.md`); nothing in this file sends e-mail or contacts a third party on its own.

## Principles
1. **Contain first, investigate second.** Revoking access is reversible; deleting evidence is not.
2. **Take a backup of the current state before changing anything** (`$B/backup.sh --label incident`). It is
   encrypted and needs your private age key to open, so it is safe to keep, and labelled backups are never pruned by the
   nightly run.
   **For a data-loss or corruption incident also stop the nightly backups** (`systemctl stop beanlog-backup.timer`): each
   night's backup of a damaged database would thin out older good ones. Copy the last good backup somewhere safe first
   (`cp -a /var/backups/beanlog/beanlog-<good> /root/keep/`), and start the timer again (`systemctl start beanlog-backup.timer`)
   only after recovery.
3. **Tell the affected people** what happened, what data was involved and what you did, in plain words, as soon as
   you know. Write the facts down in `docs/beta-readiness.md` (cause, fix, follow-up) afterwards.
4. Do not publish details that identify a friend. Keep notes minimal.

## Severity
| Level | Examples | Target |
|---|---|---|
| S1 | Suspected unauthorised access to data, leaked secret or backup key, data loss or corruption | contain within the hour |
| S2 | App or database down, certificate expired, backups failing, disk full | restore service the same day |
| S3 | Slow, single account problem, noisy alerts | next convenient day |

## Triage: what is wrong?
```bash
$B/healthcheck.sh                       # one OK/FAIL/WARN line per check
journalctl -u beanlog-healthcheck -n 20 --no-pager
docker ps -a --format '{{.Names}} {{.Status}}'
docker logs --tail 100 beanlog          # the app (also: docker logs beanlog-pg, docker logs atlas-proxy)
journalctl -u caddy -n 50 --no-pager    # TLS and ingress
journalctl -u atlas-controller -n 50 --no-pager
df -h / /var/lib/docker; free -m
$B/audit.sh                             # anything listening that should not
```

## Playbooks

### The site does not answer (S2)
1. `curl -sS https://<host>/health/ready` from your laptop. Timeout: check the provider's firewall and `ufw status`.
   Certificate error: `journalctl -u caddy` (ACME failed? DNS record changed? port 80 blocked?).
2. 502 from Caddy or Atlas: the app is down. `docker ps -a`; `docker logs beanlog`. A container you stopped by hand
   (`docker stop`/`docker kill`) is **not** restarted by Docker: start it (`$B/atlas.sh apps start beanlog`).
3. `/health/ready` reports the database failing: `docker logs beanlog-pg`; `docker exec beanlog-pg pg_isready -U postgres`.
   Out of disk is the usual cause (`df -h`); free space (old `beanlog_pre_restore_*` databases, `photos.pre-restore-*`
   directories, old images: `docker images`) before restarting anything.
4. App refuses to start with a preflight message: read it, it names the cause (schema behind or ahead, secrets
   unreadable, CA file missing). A schema mismatch after a bad deploy: `rollback.sh` (runbook, "Rollback").

### Suspected account compromise or a lost phone (S1 for that person)
```bash
$B/ops.sh disable friend@example.com          # ends every session, keeps the data
$B/ops.sh unlock friend@example.com           # only after you verified them out of band
$B/ops.sh recovery friend@example.com         # then give the one-time token over a different channel
```
Verify identity by a call or a message from a number you already know, never by the e-mail address alone.

### Suspected breach of the server or app (S1)
1. Cut access: `$B/ops.sh revoke-all-sessions` (everyone signs in again). If you suspect the host itself:
   `ufw deny 443` then `ufw deny 80` (the site goes dark; the data stays), or remove the DNS record at your registrar.
2. Preserve: `$B/backup.sh --label incident`; `journalctl --since '-3 days' > /root/incident-journal.txt`;
   `docker logs beanlog > /root/incident-app.log 2>&1`. Do not reboot unless you must (memory is evidence).
3. Look: `last -a | head`, `journalctl _COMM=sshd | tail -50`, `docker ps -a`, `ss -tlnp`, unexpected files under
   `/etc/systemd/system` and `/root/.ssh/authorized_keys`, `$B/audit.sh`.
4. Rotate everything the server held (runbook "Rotating secrets"): database role passwords, the Atlas token, the private
   CA. Your backup **private** key is not on the server; if it ever was, generate a new key pair, re-encrypt or retire old backups.
5. If the host is not trustworthy, rebuild on a fresh server and restore from the last good backup
   (`restore.sh live`, runbook "Disaster recovery"). Sessions are revoked by the restore, so every friend signs in again.
6. Tell the friends (principle 3). Beta data is personal (coffee notes, photos, e-mail address, hashed password).

### A secret leaked (S1)
| Secret | What to do |
|---|---|
| Database role password | Runbook "Rotating secrets"; restart the app. |
| Atlas controller token | Replace `ATLAS_API_TOKEN` in `/etc/atlas/controller.env`, `systemctl restart atlas-controller`. The controller listens on loopback only, so the exposure needs shell access first. |
| age **private** key | Everything encrypted to it is readable by whoever holds it. Create a new key, replace the recipient in `/etc/beanlog/backup.recipients`, take a fresh backup, delete old backups everywhere. |
| Backup ssh key | Remove its public half from the storage host; create a new one. |
| An invite code | `ops.sh revoke-invite ID`. |
| A friend's temporary password | `ops.sh reset-password` again and ask them to change it. |

### Data loss or corruption (S1/S2)
1. Stop writes: `$B/atlas.sh apps stop beanlog`, and stop the nightly backup so it cannot age out good copies:
   `systemctl stop beanlog-backup.timer`.
2. Back up what is left (`backup.sh --label incident` still works while PostgreSQL runs).
3. Find the last good backup (`ls -1 /var/backups/beanlog`) and rehearse it first: `restore.sh drill DIR --identity KEY`.
4. `restore.sh live DIR --identity KEY --yes` then `deploy.sh <image>`. The previous database stays as
   `beanlog_pre_restore_<epoch>` for inspection until you drop it.
5. Tell people which period is lost (the recovery point is the backup interval, up to 24 hours).

### Disk full
`docker system df` and `du -xh /var/lib/docker/volumes | sort -h | tail`. Backups: local copies are pruned to
thinned to daily 7 / weekly 4 / monthly 3 (labelled ones such as `incident` and `pre-rollback` are never pruned automatically; delete old ones by hand); check `/var/backups/beanlog`. Journal: capped at 500 MB. Container logs: capped at 30 MB each.

### Certificate problems
Public certificate (Caddy/ACME): `journalctl -u caddy | grep -i -E 'error|obtain'`. Common causes: DNS A record not
pointing here, port 80 closed at the provider firewall, rate limit after repeated failures (wait an hour). Never
disable HTTPS to "make it work".
Database certificate (private CA): `$B/secrets.sh renew-cert && docker restart beanlog-pg` (the app reconnects).

## After the incident
Write the timeline and the fix in `docs/beta-readiness.md`; add a check to `healthcheck.sh` if a monitor would have
caught it earlier; re-run `$B/restore.sh drill` on a fresh backup if anything touched the database.

## Contact and escalation
Single operator: the owner. Placeholders to fill before inviting anyone (owner decision): a phone number or chat
handle where friends reach you, and a second person who can read this file if you are unavailable.
