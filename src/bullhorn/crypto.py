"""Fernet-based encryption/decryption for per-tenant Bullhorn OAuth credentials.

Uses MultiFernet so that a KEK rotation can be performed without re-encrypting
all existing rows at once: the previous KEK stays in the ring (via
BULLHORN_CREDS_KEK_PREVIOUS) until all rows have been re-encrypted under the
new primary KEK.

Key ring order: [primary_key, ...previous_keys]
- encrypt always uses the first (primary) key
- decrypt tries each key in order until one succeeds
"""

from __future__ import annotations

from cryptography.fernet import Fernet, MultiFernet


def _build_fernet() -> MultiFernet:
    """Build a MultiFernet key ring from the current settings.

    Raises ValueError if BULLHORN_CREDS_KEK is empty — a missing KEK is a
    configuration error, not a runtime condition to suppress.
    """
    # Import here so monkeypatching settings in tests takes effect at call time.
    from src.config.settings import settings

    primary = settings.BULLHORN_CREDS_KEK
    if not primary:
        raise ValueError(
            "BULLHORN_CREDS_KEK is not set. "
            "Provide a base64-urlsafe Fernet key in the environment."
        )

    keys: list[Fernet] = [Fernet(primary.encode())]

    previous = settings.BULLHORN_CREDS_KEK_PREVIOUS
    if previous:
        keys.append(Fernet(previous.encode()))

    return MultiFernet(keys)


def encrypt_credentials(plain: str) -> str:
    """Encrypt a plaintext credential string and return the ciphertext as str.

    Uses the primary KEK (BULLHORN_CREDS_KEK) for encryption. Returns str,
    not bytes, so the result can be stored directly in a TEXT column.
    """
    mf = _build_fernet()
    return mf.encrypt(plain.encode()).decode()


def decrypt_credentials(encrypted: str) -> str:
    """Decrypt a ciphertext credential string and return the plaintext.

    Tries each key in the ring in order (primary first, then previous keys).
    Raises cryptography.fernet.InvalidToken if no key in the ring can decrypt.
    """
    mf = _build_fernet()
    return mf.decrypt(encrypted.encode()).decode()
