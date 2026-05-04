# Plan 03 — Phone E.164 normalization

**Branch:** `feature/phone-normalization`
**Effort:** 0.5 day
**Depends on:** Plan 01 (`candidate_phone` column exists)
**Unblocks:** Plan 04 (sync worker writes normalized phones)
**Sub-agent:** `test-writer` (drives TDD), then implementation

## Goal

A single helper `src.utils.phone.normalize_to_e164(raw: str, default_region: str = "US") -> str | None` that converts arbitrary Bullhorn phone strings to strict E.164 format Twilio accepts (`+15551234567`).

## Why now

Bullhorn returns phone numbers in many formats (`(555) 123-4567`, `555.123.4567`, `+1-555-123-4567`, `5551234567`, sometimes empty, sometimes with extensions). Twilio rejects anything that isn't strict E.164. Without normalization, `send_sms` will 400 on real data.

## Files touched

**New:**
- `src/utils/__init__.py` (if not exists)
- `src/utils/phone.py`
- `tests/unit/test_phone_normalization.py`

**Modified:**
- `requirements.txt` (or `pyproject.toml`) — add `phonenumbers`

**Untouched:**
- Everything else. This is a pure helper module. Plan 04 will import it.

## Existing code to reuse

- None — this is net-new functionality. Lives in `src/utils/` to avoid circular imports.

## Library

[`phonenumbers`](https://pypi.org/project/phonenumbers/) (Python port of Google's libphonenumber). Battle-tested, tiny, no transitive deps that matter.

## API

```python
def normalize_to_e164(raw: str | None, default_region: str = "US") -> str | None:
    """
    Normalize an arbitrary phone string to strict E.164 (e.g. "+15551234567").

    Returns None if input is None, empty, or unparseable.
    Returns None if the parsed number is not a valid number per libphonenumber.
    Strips extensions ("x1234", "ext 5"); we cannot reach extensions via SMS.
    Default region is "US" (the pilot is US-only). Pass other ISO-3166-1 alpha-2
    for non-US tenants in v2+.
    """
```

## Tests — failing tests FIRST

| # | Input | Expected output |
|---|---|---|
| 1 | `"(555) 123-4567"` | `"+15551234567"` |
| 2 | `"555.123.4567"` | `"+15551234567"` |
| 3 | `"+1-555-123-4567"` | `"+15551234567"` |
| 4 | `"5551234567"` | `"+15551234567"` |
| 5 | `"+15551234567"` (already E.164) | `"+15551234567"` |
| 6 | `"555-1234"` (too short) | `None` |
| 7 | `""` | `None` |
| 8 | `None` | `None` |
| 9 | `"abc"` | `None` |
| 10 | `"555-123-4567 x1234"` (extension) | `"+15551234567"` (extension stripped) |
| 11 | `"+44 20 7946 0958"` (UK) | `"+442079460958"` |
| 12 | `"+1 (555) FAKE-NUM"` (letters) | `None` (libphonenumber rejects) |

## Acceptance criteria

- [ ] All 12 test cases pass
- [ ] `phonenumbers` added to dependency manifest
- [ ] Function has type hints + 3-line docstring
- [ ] No `print()` calls
- [ ] Used nowhere yet (Plan 04 introduces the first call site)

## Verification

```bash
pytest -x tests/unit/test_phone_normalization.py
ruff check src/utils/phone.py
```

## Out of scope

- SMS-capability lookup (`is_mobile()` from libphonenumber) — useful but not needed for v1; some W2 contractors only have landlines and we want to surface that in HITL anyway.
- Per-tenant default region (some agencies place internationally). Defaults to "US" for v1; the parameter exists for v2.
- Storing original raw value alongside normalized — Plan 01 only adds `candidate_phone`. If we need provenance later, add a `candidate_phone_raw` column then.

## Risks

- **Risk:** `phonenumbers` library has a 1MB+ data file embedded; bumps Docker image size.
  **Mitigation:** ~irrelevant — image is already 200MB+ Python+deps. Net change <1%.
