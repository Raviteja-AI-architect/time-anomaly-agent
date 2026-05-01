---
name: gen-kek
description: Generate a fresh Fernet KEK for encrypting Bullhorn credentials at rest.
---

# /gen-kek

Generates a 32-byte urlsafe-base64 Fernet key for use as `BULLHORN_CREDS_KEK`. Prints with usage instructions.

## Usage

```
/gen-kek
```

## Steps

1. Run: `python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"`
2. Print the output with these instructions verbatim:
   ```
   Generated Fernet KEK:
       <key>

   Add to your .env file:
       BULLHORN_CREDS_KEK=<key>

   IMPORTANT:
   - Never commit this key to git
   - Per-environment keys: dev, staging, prod each get their own
   - Rotation: see src/bullhorn/auth.py — supports MultiFernet (PREVIOUS + current)
   - Losing this key means all stored Bullhorn credentials become unreadable
   ```
3. Do NOT write the key anywhere on disk. Print only.

## Acceptance

- One key printed
- Instructions visible
- Key is the right length (44 chars urlsafe-base64 with `=` padding)
- Nothing written to disk

## Why this is a skill

The cryptography one-liner is forgettable. Wrapping it as `/gen-kek` removes friction and the printed warnings reduce the chance of accidental git commits.
