# Closed beta operator runbook

Commands run inside the BeanLog container (`docker exec -i beanlog-core …` on the Mac alpha; the
same on the beta server). Never print passwords. Nothing here sends e-mail.

## Invite a friend
```bash
docker exec beanlog-core python -m app.identity.admin create-invite --days 7 --note "Sam"   # code shown once
docker exec beanlog-core python -m app.identity.admin list-invites                          # open / used / expired / revoked
docker exec beanlog-core python -m app.identity.admin revoke-invite --id 3                  # a leaked or wrong invite
```
Send the code on a different channel from the web address. The beta spec must set
`BEANLOG_REGISTRATION=invite` (the personal alpha stays `closed`).

## Help a friend who is locked out or forgot the password
1. Verify it is them out of band (a call or a message from a known number, not the e-mail address alone).
2. Lockout (5 wrong passwords, 15 minutes): `… admin unlock-account --email E`.
3. Password: `read -rs PW; printf '%s\n' "$PW" | docker exec -i beanlog-core python -m app.identity.admin reset-password --email E --password-stdin; unset PW`
   then give the temporary password over a different channel and ask them to change it (the web app's password setting; the API route is `POST /api/v1/auth/password`).
   Every session of the account is ended.

## Emergency access revocation
- One person: `… admin disable-account --email E` (ends every session; data kept).
- Everyone: `… admin revoke-all-sessions`, or stop the app (`atlas apps stop beanlog-core`; do not use this on the personal Mac before a shutdown).
- Withdraw the public address: remove the ingress route (Caddy) or the DNS record.

## Export or delete a person's data (they asked)
```bash
docker exec beanlog-core python -m app.identity.admin export-account --email E --out /data/exports/E-20261212
# copy it out with docker cp, give it to them over a secure channel, then remove the directory
docker exec beanlog-core python -m app.identity.admin delete-account --email E --confirm-email E --dry-run
docker exec beanlog-core python -m app.identity.admin delete-account --email E --confirm-email E
```
Deletion removes rows, photo files, sessions and the account; backups keep the data until they rotate
(up to about 3 months). PostgreSQL deletion is **not implemented yet**: the SQLite beta can do it today.
Record the request and the date in your support notes (no personal data beyond what is needed).

## Read feedback
`docker exec beanlog-core python -m app.identity.admin list-feedback`. Screenshots are in `/data/feedback/`.

## Health, backup, restore
`deploy/core-status.sh`; backups `deploy/core-backup.sh`; restore `docs/personal-alpha.md` §5;
after any restore every user must sign in again and phones re-bootstrap.

## Incident checklist
1. Stop the bleeding (disable the account, revoke sessions, stop the app, withdraw the address).
2. Take a backup of the current state before changing anything.
3. Read `docker logs beanlog-core` and `~/Library/Logs/beanlog-core-backup.log` (or the server's journal).
4. Tell affected friends what happened and what you did, in plain words.
5. Write down cause, fix and follow-up in `docs/beta-readiness.md`.
