---
name: new-detector
description: Scaffold a detector + failing test pair, then hand off to test-writer and detector-builder sub-agents.
---

# /new-detector

Creates the detector + test file pair for a new alert detector, then drives the TDD cycle: failing test first, then implementation.

## Usage

```
/new-detector <name>
```

Examples:
- `/new-detector a1`     (Group A, first miss)
- `/new-detector a2`     (Group A, consecutive miss)
- `/new-detector c`      (Group C, hours over limit + variance)
- `/new-detector b`      (Group B — stub only, BRD incomplete)

## Steps

1. Validate `<name>` matches `[a-z][a-z0-9_]*` and isn't already taken.
2. Create empty files:
   - `src/agent/detectors/<name>.py`
   - `tests/unit/test_detector_<name>.py`
3. Invoke the `test-writer` sub-agent with the detector name and the relevant BRD section. The test-writer:
   - Reads the BRD spec
   - Writes failing tests covering: happy path, each trigger condition, exception suppression, duplicate alert suppression
   - Runs pytest — tests MUST fail
4. Once tests are failing, invoke the `detector-builder` sub-agent. The detector-builder:
   - Reads the failing tests as the spec
   - Writes the detector implementation
   - Runs pytest until green
5. Run `/review-diff` and report any blockers.

## Acceptance

- Two new files exist (detector + test)
- Tests are green
- Detector follows the rules in `.claude/agents/detector-builder.md`: pure logic, no Bullhorn calls, idempotent, exception-aware, duplicate-aware
- code-reviewer returns APPROVED

## Special case: Group B

For `b`, the detector is a stub. The test-writer writes a single test that asserts the function raises `NotImplementedError`. The detector-builder writes the stub with the BRD-tagged TODO comment.
