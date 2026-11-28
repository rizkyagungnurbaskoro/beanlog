---
paths:
  - "backend/tests/**"
  - "**/*.test.{ts,tsx}"
  - "backend/pytest.ini"
  - "backend/conftest.py"
---

# Testing rule
- Follow `beanlog-test-engineering`: deterministic, isolated DB, no network.
- Report only tests that actually ran, with results.
