# Contributing to BeanLog

Thanks for helping improve BeanLog. Start with the [local setup in the README](README.md#run-locally) and the [development guide](docs/development.md). For a suspected vulnerability, do not open a public issue or pull request; follow [SECURITY.md](SECURITY.md) instead.

## Before you start

- Base changes on `release/public-v0.1`, the public default branch.
- Open an issue before a large feature, a dependency change, a database-schema change or a public API change so the scope can be discussed first.
- Keep each change focused. Follow the existing FastAPI/SQLAlchemy and React/TypeScript patterns rather than introducing a parallel structure.
- Use synthetic accounts and data in tests and examples. Never include credentials, personal databases, backups, private hostnames or `.env` files.

## Development checks

Run the checks relevant to your change before submitting it:

```bash
cd backend
.venv/bin/python -m pytest
```

```bash
cd frontend
npm run lint
npm run typecheck
npm test
npm run build
```

Database, authentication or workspace-isolation changes also need the PostgreSQL test tier described in [docs/development.md](docs/development.md#testing-tiers-scriptstestsh). Add a regression test for each bug fix where practical, and report exactly which checks you ran.

## Pull requests

- Describe the user-facing or operational effect, the implementation approach and the verification performed.
- Keep generated files, dependency locks and unrelated formatting out of the diff unless they are required for the change.
- Link the relevant issue and call out any follow-up work or unverified platform coverage.
- Contributions are distributed under the repository's [MIT License](LICENSE).
