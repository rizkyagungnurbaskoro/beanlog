# Beta acceptance (Phase 8A)

Two suites, both against a real uvicorn with synthetic data in a throw-away data directory.

* `backend/tests/acceptance/beta_multiuser.py` (HTTP, three concurrent users, cross-account attacks, auth limits):
  `backend/.venv/bin/python backend/tests/acceptance/beta_multiuser.py --workdir <scratch>`; PostgreSQL:
  `scripts/pg-dev.sh up 16 && eval "$(scripts/pg-dev.sh env 16)"` then add `--backend postgresql`; `scripts/pg-dev.sh down 16` afterwards.
  Takes about 2 minutes (it waits for a 1-minute recovery token to expire and for the 30 s refresh grace).
* `docs/qa/beta-browser-acceptance.mjs` (headless Chrome, SPA served by the backend over self-signed https, CSP check, invite,
  recovery, export, feedback, deletion, screenshots). Needs `playwright-core` installed in a scratch directory (not a project dependency),
  the SPA built with `npx vite build --outDir <scratch>/dist` (never plain `npm run build`), a migrated empty data dir and the server started with
  `BEANLOG_ENV=production BEANLOG_REGISTRATION=invite BEANLOG_PUBLIC_BASE_URL=https://beta.example.test:8443 BEANLOG_ALLOWED_HOSTS=beta.example.test:8443
  BEANLOG_FRONTEND_DIR=<dist> BEANLOG_FORWARDED_ALLOW_IPS=127.0.0.1` plus `--ssl-keyfile/--ssl-certfile`. See the header of the script for its env variables.
