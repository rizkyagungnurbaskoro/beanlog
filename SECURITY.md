# Security Policy

## Supported scope

Security reports are accepted for the code on `release/public-v0.1`, the repository's public default branch. Other branches, historical experiments and third-party services are outside this policy unless the maintainer explicitly says otherwise.

The source release is separate from the hosted BeanLog service, which remains an invite-only closed beta. Do not test against another person's account, data or self-hosted instance. Use a local instance with synthetic data only.

## Report a vulnerability privately

Use GitHub's private vulnerability reporting route:

**[Open a private security advisory for BeanLog](https://github.com/rizkyagungnurbaskoro/beanlog/security/advisories/new)**

Do not open a public issue, pull request or discussion for a suspected vulnerability. Include:

- the affected branch or commit and deployment mode (SQLite or PostgreSQL);
- the security impact and the conditions required to trigger it;
- a minimal reproduction using synthetic data;
- any suggested mitigation, if known.

The maintainer will triage the report and coordinate validation, a fix and disclosure with the reporter. Please keep the details private until that coordination is complete.
