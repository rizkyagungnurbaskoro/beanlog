---
paths:
  - "backend/**/*.py"
  - "backend/requirements.txt"
---

# Backend rule
- Follow the `beanlog-backend-engineering` skill.
- Use `backend/.venv/bin/python`; never install into system Python.
- `requirements.txt` changes need owner approval.
- Keep routers thin; business logic outside the HTTP layer.
