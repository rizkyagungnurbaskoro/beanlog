---
paths:
  - "backend/app/db/**"
  - "backend/app/**/models.py"
  - "backend/alembic/**"
  - "backend/alembic.ini"
---

# Database rule
- Schema changes only via reviewed Alembic migrations; architect reviews schema decisions.
- SQLite with `foreign_keys=ON`, UTC timestamps, units in column names.
- Never commit or read personal databases (`*.db`, `*.sqlite*`); tests use isolated temp databases.
