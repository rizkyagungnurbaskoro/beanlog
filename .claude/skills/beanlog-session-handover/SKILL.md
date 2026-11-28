---
name: beanlog-session-handover
description: "Maintain concise session continuity in docs/progress.md. Use at meaningful checkpoints (phase/feature complete, decision made, before compaction or ending a session) and when resuming work."
---

# BeanLog Session Handover

`docs/progress.md` holds only current state, in these sections:
- Current phase · Active branch
- Completed changes (latest checkpoint, bullets)
- Important decisions (with date; link ADRs)
- Verified tests (command → result, actually run)
- Known issues
- Pending approvals
- Next actionable step (one)

Rules: replace stale content rather than appending a log; keep under ~60 lines; no conversation history, no personal data. Update at checkpoints, not after trivial tasks. When resuming, read this file before anything else.
