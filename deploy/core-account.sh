#!/bin/sh
# Create a BeanLog Core account. The password is typed twice at a hidden prompt, goes to the
# container on stdin and is never an argument, a file or output. Run it in Terminal.app.
#   deploy/core-account.sh you@example.com
set -eu
[ $# -eq 1 ] || { echo "usage: $0 EMAIL" >&2; exit 2; }
[ -t 0 ] || { echo "run this in an interactive Terminal (a hidden prompt is needed)" >&2; exit 2; }
printf 'New password (min length is enforced by Core): '; stty -echo; read -r PW; stty echo; echo
printf 'Repeat password: '; stty -echo; read -r PW2; stty echo; echo
[ "$PW" = "$PW2" ] || { echo "passwords differ; nothing created" >&2; exit 1; }
printf '%s\n' "$PW" | docker exec -i beanlog-core python -m app.identity.admin create-account --email "$1" --password-stdin
unset PW PW2
docker exec beanlog-core python -m app.identity.admin status
