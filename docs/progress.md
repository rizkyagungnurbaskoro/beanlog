# Progress

**Mission:** autonomous delivery of the first BeanLog Coffee Library product preview (owner brief, 2026-11-29): 3C merge → 3D photos → 3E design → 3F frontend → 3G integration → local launch. Local commits and `--no-ff` merges are authorized; never push.
**Current milestone:** 3E/3F — design system and functional frontend (`feat/coffee-library-ui`).

## Completed
- Phases 1, 2, 3B merged (`5826c69`, `d7018f9`, `7f25b8d`). Phase 3C merged to `main` as `fa50a01` (`merge: integrate BeanLog coffee inventory`).
- Phase 3D photos on `feat/coffee-photography`: `coffee_photo` + migration `e3a9d7c41f58` (head), raw-body bounded streaming upload, header sniffing, generated keys, primary photo, 4 triggers, orphan/missing report (`python -m app.photos.maintenance`), coffee `primary_photo_id`/`photo_count`. See ADR-5 in `docs/architecture.md`.

## Decisions
- ADR-4 (inventory) and ADR-5 (photos) in `docs/architecture.md`.
- Photo upload is a raw request body (no multipart), so no dependency change; `python-multipart` was already pinned and stays unused.
- Inventory migration tests now target revision `c7e25b94d1a3` explicitly; the head/drift tests include photos.

## Verified (2026-11-29)
3C merge: `pytest` 972 passed, `pip check` ✓, Alembic head→base→head on a temp DB, 9 inventory triggers, `foreign_key_check` clean.
3D: `pytest` 994 passed (972 existing + 22 photo tests), `pip check` ✓, compile ✓; mutation check: removing the post-rename unlink fails the commit-failure test.

## Known issues
- `backend/.env.example` can't be read or edited (`.env.*` deny rule); `BEANLOG_TIMEZONE` status there unverified.
- Photos: no thumbnails, EXIF kept, header-only validation (documented).
- Future rebuilds of `coffee_bag` / `inventory_event` need the SQLite 12-step procedure.
- Search/case-insensitivity is ASCII-only.

## Next step
3E design direction + tokens, then the 3F frontend.
