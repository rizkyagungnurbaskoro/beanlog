# Closed-beta host package (Linux VPS)

Reproducible install for the 3-5 person closed beta: Atlas (private controller) + Caddy (TLS ingress) + private
PostgreSQL + encrypted backups. Operator guide: `docs/beta/operator-runbook.md`; incidents: `docs/beta/incident-response.md`;
sizing, cost and rehearsal evidence: `docs/beta/hosting-options.md`. Source tree is expected at `/opt/beanlog`.

| Script | Purpose |
|---|---|
| `beta.env.example` | the only hand-edited, non-secret configuration (`/etc/beanlog/beta.env`) |
| `install.sh` | Docker check, Atlas user/binaries/controller unit, Caddy, ufw + DOCKER-USER, journald caps; `install.sh timers` enables backup/health timers |
| `secrets.sh` | root-only secret files and the private CA, distributed per container (`*_FILE`) |
| `pg-init.sh` | network (pinned subnet), volumes, PostgreSQL container, roles and database |
| `build-image.sh`, `render-spec.sh`, `atlas-beanlog-beta.json` | image build on the server; secret-free Atlas spec |
| `deploy.sh`, `migrate.sh`, `rollback.sh` | gated deploy (backup, stop, migrate, deploy, verify) and rollback |
| `backup.sh`, `backup-verify.sh`, `restore.sh` | age-encrypted pg_dump + files, off-server copy, restore drill and live restore |
| `healthcheck.sh`, `audit.sh`, `firewall.sh` | monitor (systemd timer), exposure audit, ufw |
| `ops.sh`, `atlas.sh` | operator commands (invites, recovery, export, delete), Atlas CLI with the token |
| `caddy/`, `systemd/`, `postgres/` | templates and unit files |
| `rehearsal/` | the disposable-VM rehearsal (`sync.sh` from the Mac, `guest.sh` inside the VM) |

Nothing here contains a secret value. Never run `rehearsal/` anywhere but a disposable VM: its `cleanup` stage removes
the stack it installed.
