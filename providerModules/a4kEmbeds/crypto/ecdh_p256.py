# -*- coding: utf-8 -*-
"""P-256 ECDH helpers (vendored python-ecdsa)."""

from __future__ import annotations

from providerModules.a4kEmbeds.crypto.ecdsa import NIST256p, SigningKey, VerifyingKey
from providerModules.a4kEmbeds.crypto.ecdsa.ecdh import ECDH

# Embedded server static public keys from crush.wasm data section (key_id index).
SERVER_PUBLIC_KEYS = {
    2: bytes.fromhex(
        "045c88a0ae33c683a4872590b04b22f4774a4fe1c6ecf74785c74a919a71207ca9"
        "4f9e6b5a7854c3aa3b44ee46bc444fea694b9f23bcd80f864ecbef48c1ef6e14"
    ),
}

CURVE_ORDER = NIST256p.order


def generate_keypair_from_scalar(scalar: int) -> tuple[SigningKey, bytes]:
    """Return (SigningKey, 65-byte uncompressed public key 0x04||X||Y)."""
    if scalar <= 0 or scalar >= CURVE_ORDER:
        raise ValueError("invalid P-256 scalar")
    private_key = SigningKey.from_secret_exponent(scalar, curve=NIST256p)
    public_key = private_key.get_verifying_key().to_string("uncompressed")
    return private_key, public_key


def shared_secret(ephemeral_private: SigningKey, key_id: int) -> bytes:
    """ECDH shared secret (32-byte x coordinate) with server key_id."""
    server_bytes = SERVER_PUBLIC_KEYS.get(key_id)
    if not server_bytes:
        raise ValueError(f"unknown cinejoy server key_id {key_id}")
    server_key = VerifyingKey.from_string(server_bytes, curve=NIST256p)
    ecdh = ECDH(curve=NIST256p, private_key=ephemeral_private, public_key=server_key)
    return ecdh.generate_sharedsecret_bytes()
