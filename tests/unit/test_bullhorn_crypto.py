"""Unit tests for src/bullhorn/crypto.py

Spec: Phase 4a — Fernet-based encrypt/decrypt for per-tenant Bullhorn credentials.

Behaviour under test:
  - round-trip: decrypt(encrypt(plain)) == plain
  - encrypt returns str, not bytes
  - decrypting with a wrong key raises InvalidToken
  - key rotation: data encrypted with old_key decrypts when MultiFernet ring is
    [new_key, old_key] (BULLHORN_CREDS_KEK_PREVIOUS rotation scenario)
  - missing/empty BULLHORN_CREDS_KEK raises an error at call time

All tests patch settings rather than touching real env vars.
Fernet keys are generated in-test via Fernet.generate_key() — no hardcoded secrets.
"""

from __future__ import annotations

import pytest
from cryptography.fernet import Fernet, InvalidToken


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _fernet_key() -> str:
    """Generate a fresh Fernet key and return it as a str (base64-urlsafe)."""
    return Fernet.generate_key().decode()


# ---------------------------------------------------------------------------
# Test 1 — round-trip: decrypt(encrypt(x)) == x
# ---------------------------------------------------------------------------


def test_round_trip(monkeypatch: pytest.MonkeyPatch) -> None:
    """encrypt_credentials followed by decrypt_credentials must return the original string."""
    from src.bullhorn import crypto
    from src.config.settings import settings

    key = _fernet_key()
    monkeypatch.setattr(settings, "BULLHORN_CREDS_KEK", key)
    monkeypatch.setattr(settings, "BULLHORN_CREDS_KEK_PREVIOUS", "")

    # Re-import after patching to pick up the new settings values
    from src.bullhorn.crypto import decrypt_credentials, encrypt_credentials

    plaintext = "super-secret-access-token-abc123"
    encrypted = encrypt_credentials(plaintext)
    recovered = decrypt_credentials(encrypted)

    assert recovered == plaintext, (
        f"Round-trip failed: expected {plaintext!r}, got {recovered!r}"
    )


# ---------------------------------------------------------------------------
# Test 2 — encrypt returns str, not bytes
# ---------------------------------------------------------------------------


def test_returns_str(monkeypatch: pytest.MonkeyPatch) -> None:
    """encrypt_credentials must return a str, not a bytes object."""
    from src.config.settings import settings

    key = _fernet_key()
    monkeypatch.setattr(settings, "BULLHORN_CREDS_KEK", key)
    monkeypatch.setattr(settings, "BULLHORN_CREDS_KEK_PREVIOUS", "")

    from src.bullhorn.crypto import encrypt_credentials

    result = encrypt_credentials("some plaintext")

    assert isinstance(result, str), (
        f"encrypt_credentials must return str, got {type(result).__name__}"
    )
    assert not isinstance(result, bytes), (
        "encrypt_credentials must not return bytes"
    )


# ---------------------------------------------------------------------------
# Test 3 — wrong key raises InvalidToken
# ---------------------------------------------------------------------------


def test_wrong_key_raises(monkeypatch: pytest.MonkeyPatch) -> None:
    """Decrypting ciphertext produced with key_a using key_b must raise InvalidToken."""
    from src.config.settings import settings

    key_a = _fernet_key()
    key_b = _fernet_key()

    # Encrypt with key_a
    monkeypatch.setattr(settings, "BULLHORN_CREDS_KEK", key_a)
    monkeypatch.setattr(settings, "BULLHORN_CREDS_KEK_PREVIOUS", "")

    from src.bullhorn.crypto import encrypt_credentials

    ciphertext = encrypt_credentials("secret")

    # Now try to decrypt with key_b only
    monkeypatch.setattr(settings, "BULLHORN_CREDS_KEK", key_b)
    monkeypatch.setattr(settings, "BULLHORN_CREDS_KEK_PREVIOUS", "")

    from src.bullhorn.crypto import decrypt_credentials

    with pytest.raises(InvalidToken):
        decrypt_credentials(ciphertext)


# ---------------------------------------------------------------------------
# Test 4 — key rotation: old-key ciphertext decrypts with [new_key, old_key] ring
# ---------------------------------------------------------------------------


def test_key_rotation(monkeypatch: pytest.MonkeyPatch) -> None:
    """Data encrypted under old_key must decrypt successfully when the MultiFernet ring
    contains [new_key, old_key] via BULLHORN_CREDS_KEK_PREVIOUS=old_key."""
    from src.config.settings import settings

    old_key = _fernet_key()
    new_key = _fernet_key()

    # Step 1: encrypt with old_key (simulates pre-rotation ciphertext in DB)
    monkeypatch.setattr(settings, "BULLHORN_CREDS_KEK", old_key)
    monkeypatch.setattr(settings, "BULLHORN_CREDS_KEK_PREVIOUS", "")

    from src.bullhorn.crypto import encrypt_credentials

    ciphertext = encrypt_credentials("rotation-test-payload")

    # Step 2: rotate — new_key is primary, old_key is in the previous slot
    monkeypatch.setattr(settings, "BULLHORN_CREDS_KEK", new_key)
    monkeypatch.setattr(settings, "BULLHORN_CREDS_KEK_PREVIOUS", old_key)

    from src.bullhorn.crypto import decrypt_credentials

    recovered = decrypt_credentials(ciphertext)

    assert recovered == "rotation-test-payload", (
        f"Key rotation failed: expected 'rotation-test-payload', got {recovered!r}"
    )


# ---------------------------------------------------------------------------
# Test 5 — missing/empty BULLHORN_CREDS_KEK raises an error
# ---------------------------------------------------------------------------


def test_missing_kek_raises_on_encrypt(monkeypatch: pytest.MonkeyPatch) -> None:
    """When BULLHORN_CREDS_KEK is an empty string, encrypt_credentials must raise
    an error (ValueError or similar) rather than silently produce invalid ciphertext."""
    from src.config.settings import settings

    monkeypatch.setattr(settings, "BULLHORN_CREDS_KEK", "")
    monkeypatch.setattr(settings, "BULLHORN_CREDS_KEK_PREVIOUS", "")

    from src.bullhorn.crypto import encrypt_credentials

    with pytest.raises(Exception):
        encrypt_credentials("some plaintext")


def test_missing_kek_raises_on_decrypt(monkeypatch: pytest.MonkeyPatch) -> None:
    """When BULLHORN_CREDS_KEK is an empty string, decrypt_credentials must raise
    an error rather than silently fail or return garbage."""
    from src.config.settings import settings

    monkeypatch.setattr(settings, "BULLHORN_CREDS_KEK", "")
    monkeypatch.setattr(settings, "BULLHORN_CREDS_KEK_PREVIOUS", "")

    from src.bullhorn.crypto import decrypt_credentials

    with pytest.raises(Exception):
        decrypt_credentials("gAAAAABsomefaketoken")


# ---------------------------------------------------------------------------
# Test 6 — two calls to encrypt produce different ciphertexts (Fernet nonce)
# ---------------------------------------------------------------------------


def test_encrypt_nonce_uniqueness(monkeypatch: pytest.MonkeyPatch) -> None:
    """Fernet encryption is non-deterministic (per-message nonce).
    Two encryptions of the same plaintext must not produce the same ciphertext."""
    from src.config.settings import settings

    key = _fernet_key()
    monkeypatch.setattr(settings, "BULLHORN_CREDS_KEK", key)
    monkeypatch.setattr(settings, "BULLHORN_CREDS_KEK_PREVIOUS", "")

    from src.bullhorn.crypto import encrypt_credentials

    ct1 = encrypt_credentials("same plaintext")
    ct2 = encrypt_credentials("same plaintext")

    assert ct1 != ct2, (
        "Two encryptions of the same plaintext must produce different ciphertexts "
        "(Fernet uses a per-message random IV)"
    )
