#!/usr/bin/env bash
# Operator commands for the beta. They wrap BeanLog's admin CLI in a one-shot container that holds the maintenance
# role (the serving container never has privileged database credentials). Passwords are read at a hidden prompt and
# travel on stdin only. Nothing here sends e-mail.
#   ops.sh status
#   ops.sh invite --email E [--days N] [--note TEXT]   invite bound to ONE address (code shown once); --any-email for an unbound one
#   ops.sh recovery EMAIL [--minutes N]           one-time recovery token (1-240 min, default 60) after you verified the person
#   ops.sh invites                                 list invites (open / used / expired / revoked)
#   ops.sh revoke-invite ID
#   ops.sh create-account EMAIL                    for the owner's own account (hidden password prompt)
#   ops.sh unlock EMAIL                            clear a 5-failure lockout
#   ops.sh reset-password EMAIL                    operator-set temporary password; ends every session
#   ops.sh disable EMAIL | revoke-all-sessions
#   ops.sh export EMAIL                            account export -> /var/backups/beanlog/exports/<email>-<date>/ (0700)
#   ops.sh delete EMAIL                            dry run, then asks you to type the e-mail to confirm
#   ops.sh feedback                                list feedback
#   ops.sh admin -- ARGS...                        any other `python -m app.identity.admin` command
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
# shellcheck source=lib.sh
. "$HERE/lib.sh"
need_root; load_config; docker_guard
IMAGE="$(current_image)"; [ -n "$IMAGE" ] || die "no release deployed yet"
adm() { oneshot admin "$IMAGE" "$@" ; }
cli() { adm -- -m app.identity.admin "$@"; }
cli_i() { adm -i -- -m app.identity.admin "$@"; }
prompt_pw() {   # prompt_pw VAR : hidden, twice
    local a b
    [ -t 0 ] || die "needs an interactive terminal (hidden password prompt)"
    read -rsp "Password: " a; echo; read -rsp "Repeat: " b; echo
    [ "$a" = "$b" ] || die "passwords differ; nothing changed"
    printf -v "$1" '%s' "$a"
}
cmd="${1:-}"; shift || true
case "$cmd" in
    status) cli status ;;
    invite) cli create-invite "$@" ;;
    recovery) e="${1:?email}"; shift; cli issue-recovery --email "$e" "$@"
              echo "Pass the token over a DIFFERENT channel than the address; it is shown once and works once." ;;
    invites) cli list-invites ;;
    revoke-invite) cli revoke-invite --id "${1:?id}" ;;
    create-account) prompt_pw PW; printf '%s\n' "$PW" | cli_i create-account --email "${1:?email}" --password-stdin; unset PW; cli status ;;
    unlock) cli unlock-account --email "${1:?email}" ;;
    reset-password) prompt_pw PW; printf '%s\n' "$PW" | cli_i reset-password --email "${1:?email}" --password-stdin; unset PW
                    echo "Give the temporary password over a DIFFERENT channel and ask them to change it." ;;
    disable) cli disable-account --email "${1:?email}" ;;
    revoke-all-sessions) cli revoke-all-sessions ;;
    export)
        email="${1:?email}"; safe="$(printf '%s' "$email" | tr -c 'A-Za-z0-9._-' '_')"; day="$(date -u +%Y%m%d)"
        out="/data/exports/$safe-$day"
        cli export-account --email "$email" --out "$out"
        dest="$BETA_BACKUP_DIR/exports/$safe-$day"; install -d -m 0700 "$BETA_BACKUP_DIR/exports"
        tmp="$(mktemp -d -p "$BETA_BACKUP_DIR/exports")"
        docker run --rm --network none --user 10001:10001 --read-only --cap-drop ALL --log-driver none -v "$VOL_DATA:/data:ro" \
            --entrypoint tar "$BETA_PG_IMAGE" -c -C /data "exports/$safe-$day" | tar -x -C "$tmp"
        mv "$tmp/exports/$safe-$day" "$dest"; rm -rf "$tmp"
        chmod -R go-rwx "$dest"
        echo "export copied to $dest (mode 0700). Hand it over securely, then delete it, and remove /data/exports/$safe-$day from the volume:"
        echo "  $0 admin-rm-export $safe-$day" ;;
    admin-rm-export)
        n="${1:?name}"; case "$n" in */*|.*) die "bad name";; esac
        docker run --rm --network none --user 10001:10001 --read-only --cap-drop ALL --log-driver none -v "$VOL_DATA:/data" \
            --entrypoint rm "$BETA_PG_IMAGE" -rf -- "/data/exports/$n" ;;
    delete)
        email="${1:?email}"
        cli delete-account --email "$email" --confirm-email "$email" --dry-run
        read -rp "Type the e-mail again to DELETE the account and its photos permanently: " again
        [ "$again" = "$email" ] || die "not confirmed; nothing deleted"
        cli delete-account --email "$email" --confirm-email "$email"
        echo "Backups keep this person's data until they rotate out (BETA_BACKUP_KEEP=$BETA_BACKUP_KEEP local copies; remote per its own retention)." ;;
    feedback) cli list-feedback ;;
    admin) [ "${1:-}" = -- ] && shift; cli "$@" ;;
    *) sed -n '2,22p' "$0"; exit 2 ;;
esac
