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
# DB-5: the serving process never keeps the migration or maintenance credentials. (A separate one-shot
# container is still the real boundary, because `docker inspect` shows the configured environment.)
eval "$(python -m app.ops.runtime_env)"
if [ -n "${BEANLOG_FORWARDED_ALLOW_IPS:-}" ]; then
    # Every entry must be an IP address or a CIDR at least as narrow as /24 (IPv4) or /64
    # (IPv6): not '*', not a host name, not 0.0.0.0/0 or a block that includes other containers.
    python - <<'PY' || exit 64
import ipaddress, os, sys
bad = []
for raw in os.environ["BEANLOG_FORWARDED_ALLOW_IPS"].split(","):
    raw = raw.strip()
    try:
        net = ipaddress.ip_network(raw, strict=False)
        if net.prefixlen < (24 if net.version == 4 else 64):
            raise ValueError("too broad")
    except ValueError:
        bad.append(raw)
if bad:
    sys.stderr.write("entrypoint: BEANLOG_FORWARDED_ALLOW_IPS must list proxy IP addresses or narrow CIDRs "
                     "(>= /24, >= /64); refused: %s\n" % ", ".join(repr(b) for b in bad))
    sys.exit(1)
PY
    set -- --proxy-headers --forwarded-allow-ips "$BEANLOG_FORWARDED_ALLOW_IPS"
else
    set -- --no-proxy-headers
fi
exec python -m uvicorn app.main:app --host 0.0.0.0 --port 8000 --timeout-graceful-shutdown 8 "$@"
