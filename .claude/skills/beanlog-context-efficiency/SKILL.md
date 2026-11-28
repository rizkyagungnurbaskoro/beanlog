---
name: beanlog-context-efficiency
description: "Token-efficient operating procedures, operating modes and model selection for BeanLog sessions and agents. Use when planning how to approach a task, deciding whether to delegate to an agent, or choosing a model or effort level."
---

# BeanLog Context Efficiency

## Reading
- Search (Grep/Glob) before reading; read line ranges of large files.
- Never browse `node_modules/`, `.venv/`, `dist/`, `coverage/`, `__pycache__/` unless the task requires it.
- Don't re-read unchanged files or docs already in context; reuse `docs/progress.md` instead of re-auditing.
- Keep tool output small (`| head`, `-q`, `--short`).

## Operating modes (guidelines, not pipelines)
| Mode | When | Shape |
|---|---|---|
| Quick Fix | typo, small style, bounded bug | Main session only, targeted check |
| Standard Feature | bounded functionality | ≤2 specialists if useful, acceptance criteria, tests, review if justified |
| Complex Feature | architecture, tricky logic, major UI | architect/design/domain input, owner approval, increments, full verification |
| Release | production / Atlas | platform-engineer + test-engineer + reviewer; persistence, config, security, rollback |

Never invoke every agent; never fan out parallel agents for simple tasks.

## Models
Haiku: bounded inspection/summaries · Sonnet: implementation, tests · Opus: architecture, visual direction, hard debugging, consequential review. Lowest effort that keeps correctness. Never skip required tests or security checks to save tokens.

## Agent reports
Summary · files · decisions · actual verification results · risks · owner decisions. No transcripts or code dumps.

## Compaction
Critical state lives in `docs/progress.md` (see `beanlog-session-handover`).
