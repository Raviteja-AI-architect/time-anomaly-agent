# Plan 14 — Group B detector (PARKED)

**Branch:** `feature/group-b-detector`
**Effort:** 2 days (estimated; depends on answers)
**Depends on:** **answers to `docs/group-b-questions.md`**
**Unblocks:** v1.1 launch
**Sub-agent:** `detector-builder`

## Status

🚧 **PARKED** — waiting on team answers to the 15 questions in [`docs/group-b-questions.md`](../group-b-questions.md). Sent 2026-05-03.

This plan is a stub. Once answers are received, this file will be expanded into a full plan matching the format of plans 01–13. Pilot ships **without** Group B; v1.1 ships with it.

## Goal (provisional, will be updated)

Implement the "Unapproved Time" detector currently stubbed at `src/agent/detectors/b.py` (raises `NotImplementedError`).

## What is locked

- It is a Group B detector, severity TBD (likely MEDIUM — Q9).
- It reads from `timesheets` only — no new schema columns required.
- It must be idempotent (CLAUDE.md rule #6).
- It must be suppressible via `exception_registry` if the team confirms (Q13).
- It must NOT fire on placements with `end_date < today` if the team confirms (Q12).

## What is open

Everything else — see `docs/group-b-questions.md`.

## Why this is parked, not blocked

Group B does not block A1, A2, or any C detector. The agent is fully functional with three of four detector groups. Pilot launches with what we have. This plan picks up when the spec is locked.

## Action items for Raviteja

- [ ] Send the 15 questions to the team
- [ ] Receive answers (target: 2026-05-04 EOD)
- [ ] Update this plan with answers + acceptance criteria
- [ ] Schedule Step D work after Step B + Step C complete

## Files touched (anticipated)

- `src/agent/detectors/b.py` — replace `NotImplementedError` with real detector
- `tests/unit/test_detector_b.py` — comprehensive table-driven tests
- `src/agent/nodes/run_detectors.py` — remove the try/except that catches `NotImplementedError` for B
- Possibly `src/agent/nodes/route_branch.py` — if Q7 says Group B has a different action flow than A1/A2 (e.g. emails approver instead of texting contractor)
- Possibly new state machine nodes — if Q7 introduces an "email approver and wait" step

## Verification (anticipated)

- All A1/A2/C tests still green
- New B tests green (count TBD — likely ~15 cases)
- Manual: introduce a stuck timesheet in the sandbox, observe B alert fires

## Until then

Move forward with plans 01–13. Group B is genuinely orthogonal.
