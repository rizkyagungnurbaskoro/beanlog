#!/bin/sh
# BeanLog container entrypoint: validate (and, only when BEANLOG_MIGRATE=1,
# migrate) the data volume, then run exactly one server process.
#
# Proxy trust is explicit (Phase 7E). Without BEANLOG_FORWARDED_ALLOW_IPS no
# X-Forwarded-* header is believed: the client address is the TCP peer (the
# Atlas proxy, or Docker's gateway for the loopback host port). With it, only
# the listed proxy addresses/CIDRs may set the client address and scheme. A
# wildcard is refused: anyone who can reach the port could then choose the
# address that rate limits and lockouts are keyed on.
set -eu
python -m app.ops.preflight
if [ -n "${BEANLOG_FORWARDED_ALLOW_IPS:-}" ]; then
    case "$BEANLOG_FORWARDED_ALLOW_IPS" in
        *'*'*) echo "entrypoint: BEANLOG_FORWARDED_ALLOW_IPS must list proxy addresses, not '*'" >&2; exit 64 ;;
    esac
    set -- --proxy-headers --forwarded-allow-ips "$BEANLOG_FORWARDED_ALLOW_IPS"
else
    set -- --no-proxy-headers
fi
exec python -m uvicorn app.main:app --host 0.0.0.0 --port 8000 --timeout-graceful-shutdown 8 "$@"
