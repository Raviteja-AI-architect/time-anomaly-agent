# Plan 02 — Bullhorn Note → Placement association verification

**Branch:** `feature/bh-note-verify`
**Effort:** 0.5 day
**Depends on:** none (independent of Plan 01)
**Unblocks:** confidence in `add_placement_note` write path (used in HITL resolution flow)
**Sub-agent:** `gateway-builder`

## Goal

Run a one-time live verification against Raviteja's Bullhorn sandbox to confirm whether `PUT /entity/Note` with inline `placements: [{id: N}]` actually associates the note with the placement, OR whether a separate `PUT /entity/Note/<noteId>/placements/<placementId>` association call is required.

This is the last open Bullhorn API question (per `docs/bullhorn-api/README.md` §6 item 3). Closing it before we run sync in production prevents a class of "notes attach to nothing" bugs.

## Why now

`add_placement_note` is called in the HITL resolution path (after a human marks DNW, the agent writes a note). If the inline association is silently ignored, notes would land in Bullhorn unassociated and recruiters wouldn't see them on the placement.

## Files touched

**New:**
- `scripts/verify_bullhorn_note_association.py` — standalone CLI script
- `tests/unit/test_note_association_fallback.py` — unit test for the fallback path (the script does the *real* call; the test covers the fallback logic in isolation)

**Modified (only if Q is answered "fallback needed"):**
- `src/bullhorn/ats.py::add_placement_note` — add the explicit association fallback after the create call

**Untouched:**
- Everything else.

## Existing code to reuse

- `src/bullhorn/auth.py::get_bh_session` — gives us `BhRestToken` + `restUrl`
- `src/bullhorn/ats.py::add_placement_note` — current implementation that we'll either confirm works or extend

## Tests

**Failing test FIRST:**

1. `test_add_placement_note_falls_back_when_inline_association_missing` — mock httpx so the create-Note response shows `placements: []`; assert the function then issues the `PUT /entity/Note/<noteId>/placements/<pid>` call.
2. `test_add_placement_note_skips_fallback_when_inline_works` — mock httpx so the create-Note response shows `placements: [{id: pid}]`; assert no fallback call is made.

The script itself is a manual verification, not a test — but its output is captured and pasted into `docs/bullhorn-api/README.md` §6 item 3.

## Script behavior — `scripts/verify_bullhorn_note_association.py`

```
USAGE: ENVIRONMENT=sandbox python scripts/verify_bullhorn_note_association.py \
         --tenant-slug <slug> --placement-id <bh_placement_id>

Refuses to run if ENVIRONMENT != sandbox.

Steps:
1. Get a placement to verify against (real one in the sandbox).
2. Create a Note via PUT /entity/Note with body:
     { "comments": "TAA verification — safe to delete",
       "action": "Note",
       "placements": [{"id": <pid>}] }
   Capture the response's `changedEntityId` as note_id.
3. GET /entity/Note/<note_id>?fields=id,comments,placements
4. Inspect the `placements` array in the response:
   - If it contains {id: <pid>}: PASS. Inline association works. Print to stdout:
     "RESULT: inline association WORKS — no fallback needed."
   - If empty or missing: FAIL inline. Try the explicit association:
     PUT /entity/Note/<note_id>/placements/<pid>
     Re-GET. If now associated: print "RESULT: fallback REQUIRED — explicit association call must be added."
5. Clean up: POST /entity/Note/<note_id> with isDeleted=true (or leave with comment marker).
```

## Acceptance criteria

- [ ] Script runs end-to-end against the sandbox
- [ ] Stdout reports either "inline works" or "fallback required"
- [ ] Result pasted into `docs/bullhorn-api/README.md` §6 item 3, replacing the "still unconfirmed" line
- [ ] If fallback required: `add_placement_note` updated and 2 unit tests added; full suite green

## Verification

```bash
ENVIRONMENT=sandbox python scripts/verify_bullhorn_note_association.py \
  --tenant-slug e2e-sandbox-1 --placement-id <real_pid>

# Expected stdout: clear "RESULT: ..." line, exit code 0
```

## Out of scope

- Any Bullhorn Note feature beyond placement association (file attachments, notification recipients, etc.)
- Production Bullhorn — only sandbox.

## Risks

- **Risk:** the verification leaves a junk note in the sandbox.
  **Mitigation:** Step 5 cleanup. If cleanup fails, the note text says "TAA verification — safe to delete" so a human can grep for it.
- **Risk:** sandbox behavior differs from prod for this specific endpoint.
  **Mitigation:** very unlikely for Bullhorn ATS — sandbox parity is solid. If it does, repeat against any future prod tenant's sandbox-like environment as part of onboarding.
