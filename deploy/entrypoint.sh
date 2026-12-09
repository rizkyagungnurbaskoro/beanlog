#!/bin/sh
# BeanLog container entrypoint: validate (and, only when BEANLOG_MIGRATE=1,
# migrate) the data volume, then run exactly one server process.
set -eu
python -m app.ops.preflight
exec python -m uvicorn app.main:app --host 0.0.0.0 --port 8000 --timeout-graceful-shutdown 8
