import base64
import os
from dataclasses import dataclass
from functools import lru_cache

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from django.conf import settings
from django.core.exceptions import ImproperlyConfigured

NONCE_BYTES = 12
FORMAT_VERSION = b"CHA1"


class DecryptionError(Exception):
    pass


@dataclass(frozen=True)
class Sealed:
    key_id: str
    wrapped_key: bytes
    payload: bytes


def generate_master_key():
    return base64.urlsafe_b64encode(AESGCM.generate_key(bit_length=256)).decode()


@lru_cache(maxsize=8)
def _parse_keys(raw):
    keys = {}
    for entry in filter(None, (part.strip() for part in raw.split(","))):
        key_id, _, encoded = entry.partition(":")
        if not key_id or not encoded:
            raise ImproperlyConfigured("DOCUMENT_ENCRYPTION_KEYS entries look like id:base64key")
        key = base64.urlsafe_b64decode(encoded)
        if len(key) != 32:
            raise ImproperlyConfigured(f"Encryption key '{key_id}' must be 32 bytes")
        keys[key_id] = key
    if not keys:
        raise ImproperlyConfigured("DOCUMENT_ENCRYPTION_KEYS is not set")
    return keys


def master_keys():
    return _parse_keys(settings.DOCUMENT_ENCRYPTION_KEYS)


def active_key_id():
    return next(iter(master_keys()))


def _wrap(key_id, data_key, context):
    nonce = os.urandom(NONCE_BYTES)
    return nonce + AESGCM(master_keys()[key_id]).encrypt(nonce, data_key, b"key:" + context)


def _unwrap(key_id, wrapped, context):
    try:
        master = master_keys()[key_id]
    except KeyError:
        raise DecryptionError(f"Master key '{key_id}' is not available")
    try:
        return AESGCM(master).decrypt(wrapped[:NONCE_BYTES], wrapped[NONCE_BYTES:], b"key:" + context)
    except InvalidTag:
        raise DecryptionError("The document key could not be unwrapped")


def seal(plaintext, context):
    context = context.encode() if isinstance(context, str) else context
    key_id = active_key_id()
    data_key = AESGCM.generate_key(bit_length=256)
    nonce = os.urandom(NONCE_BYTES)
    ciphertext = AESGCM(data_key).encrypt(nonce, plaintext, FORMAT_VERSION + context)
    return Sealed(key_id=key_id, wrapped_key=_wrap(key_id, data_key, context), payload=FORMAT_VERSION + nonce + ciphertext)


def open_sealed(key_id, wrapped_key, payload, context):
    context = context.encode() if isinstance(context, str) else context
    if not payload.startswith(FORMAT_VERSION):
        raise DecryptionError("Unknown document format")
    data_key = _unwrap(key_id, bytes(wrapped_key), context)
    body = payload[len(FORMAT_VERSION):]
    try:
        return AESGCM(data_key).decrypt(body[:NONCE_BYTES], body[NONCE_BYTES:], FORMAT_VERSION + context)
    except InvalidTag:
        raise DecryptionError("The document failed its integrity check")


def rewrap(key_id, wrapped_key, context):
    context = context.encode() if isinstance(context, str) else context
    data_key = _unwrap(key_id, bytes(wrapped_key), context)
    new_id = active_key_id()
    return new_id, _wrap(new_id, data_key, context)
