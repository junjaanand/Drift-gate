import base64
import hashlib

from cryptography.fernet import Fernet, InvalidToken


def _get_fernet(secret_key: str) -> Fernet:
    """Derive a valid 32-byte URL-safe base64 Fernet key from arbitrary config secret."""
    try:
        Fernet(secret_key.encode("utf-8"))
        return Fernet(secret_key.encode("utf-8"))
    except Exception:
        digest = hashlib.sha256(secret_key.encode("utf-8")).digest()
        return Fernet(base64.urlsafe_b64encode(digest))


def encrypt_secret(plaintext: str, secret_key: str) -> str:
    return _get_fernet(secret_key).encrypt(plaintext.encode("utf-8")).decode("utf-8")


def decrypt_secret(ciphertext: str, secret_key: str) -> str:
    try:
        return _get_fernet(secret_key).decrypt(ciphertext.encode("utf-8")).decode("utf-8")
    except InvalidToken as exc:
        raise ValueError("Failed to decrypt stored secret") from exc
