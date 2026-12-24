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
#
# Uvicorn's trace and debug levels are refused (from --log-level or UVICORN_LOG_LEVEL): they log raw
# request paths and query strings, which hold session ids and private values, before any redaction.
# --log-level is the only argument passed on to the server. UVICORN_LOG_CONFIG is refused as well: a
# logging configuration can set those levels itself.
set -eu
check_log_level() {
    case "$(printf '%s' "$1" | tr '[:upper:]' '[:lower:]')" in
        trace|debug)
            echo "entrypoint: log level '$1' is refused: trace and debug write request paths and query strings to the log. Use info or warning." >&2
            exit 64 ;;
    esac
}
check_log_level "${UVICORN_LOG_LEVEL:-}"
if [ -n "${UVICORN_LOG_CONFIG:-}" ]; then
    echo "entrypoint: UVICORN_LOG_CONFIG is refused: a logging configuration can turn on trace logging of request paths and query strings. Unset it." >&2
    exit 64
fi
log_level=""
previous=""
for arg in "$@"; do
    value=""
    case "$arg" in
        --log-level=*) value="${arg#--log-level=}" ;;
        *) if [ "$previous" = "--log-level" ]; then value="$arg"; fi ;;
    esac
    previous="$arg"
    if [ -n "$value" ]; then
        check_log_level "$value"
        log_level="$(printf '%s' "$value" | tr '[:upper:]' '[:lower:]')"
    fi
done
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
if [ -n "$log_level" ]; then
    set -- "$@" --log-level "$log_level"
fi
exec python -m uvicorn app.main:app --host 0.0.0.0 --port 8000 --timeout-graceful-shutdown 8 "$@"
