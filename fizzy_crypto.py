"""FIZZY crypto: ChaCha20-Poly1305 (RFC 8439) + scrypt key derivation. Pure Python, no dependencies.

This is the same authenticated cipher used by TLS 1.3, WireGuard and SSH. It is checked against the
official RFC 8439 test vectors in test_all.py. It is used for small secrets (wallet keys), so pure
Python speed is not an issue.
"""
import hashlib
import hmac
import os
import struct

M32 = 0xFFFFFFFF

# Wallet key derivation: scrypt N=2^17, r=8, p=1  (~128 MiB RAM and about a second per guess).
# That makes password guessing hundreds of thousands of times slower than plain SHA-256.
SCRYPT_N, SCRYPT_R, SCRYPT_P = 2 ** 17, 8, 1


def _rotl32(v, c):
    return ((v << c) & M32) | (v >> (32 - c))


def _qr(s, a, b, c, d):
    s[a] = (s[a] + s[b]) & M32; s[d] = _rotl32(s[d] ^ s[a], 16)
    s[c] = (s[c] + s[d]) & M32; s[b] = _rotl32(s[b] ^ s[c], 12)
    s[a] = (s[a] + s[b]) & M32; s[d] = _rotl32(s[d] ^ s[a], 8)
    s[c] = (s[c] + s[d]) & M32; s[b] = _rotl32(s[b] ^ s[c], 7)


def chacha20_block(key, counter, nonce):
    if len(key) != 32 or len(nonce) != 12:
        raise ValueError("chacha20 needs a 32-byte key and 12-byte nonce")
    init = [0x61707865, 0x3320646E, 0x79622D32, 0x6B206574] + list(struct.unpack("<8I", key)) + \
        [counter & M32] + list(struct.unpack("<3I", nonce))
    s = init[:]
    for _ in range(10):
        _qr(s, 0, 4, 8, 12); _qr(s, 1, 5, 9, 13); _qr(s, 2, 6, 10, 14); _qr(s, 3, 7, 11, 15)
        _qr(s, 0, 5, 10, 15); _qr(s, 1, 6, 11, 12); _qr(s, 2, 7, 8, 13); _qr(s, 3, 4, 9, 14)
    return struct.pack("<16I", *[(s[i] + init[i]) & M32 for i in range(16)])


def chacha20_xor(key, counter, nonce, data):
    out = bytearray()
    for i in range(0, len(data), 64):
        ks = chacha20_block(key, counter + i // 64, nonce)
        chunk = data[i:i + 64]
        out += bytes(a ^ b for a, b in zip(chunk, ks))
    return bytes(out)


def poly1305(key, msg):
    r = int.from_bytes(key[:16], "little") & 0x0FFFFFFC0FFFFFFC0FFFFFFC0FFFFFFF
    s = int.from_bytes(key[16:32], "little")
    p, acc = (1 << 130) - 5, 0
    for i in range(0, len(msg), 16):
        n = int.from_bytes(msg[i:i + 16] + b"\x01", "little")
        acc = (acc + n) * r % p
    return ((acc + s) & ((1 << 128) - 1)).to_bytes(16, "little")


def _pad16(b):
    return b"\0" * (-len(b) % 16)


def _tag(key, nonce, aad, ct):
    otk = chacha20_block(key, 0, nonce)[:32]
    mac_data = aad + _pad16(aad) + ct + _pad16(ct) + struct.pack("<QQ", len(aad), len(ct))
    return poly1305(otk, mac_data)


def aead_encrypt(key, nonce, plaintext, aad=b""):
    """Returns ciphertext || 16-byte tag."""
    ct = chacha20_xor(key, 1, nonce, plaintext)
    return ct + _tag(key, nonce, aad, ct)


def aead_decrypt(key, nonce, data, aad=b""):
    """Raises ValueError if the tag does not match (wrong key/password or tampered data)."""
    if len(data) < 16:
        raise ValueError("ciphertext too short")
    ct, tag = data[:-16], data[-16:]
    if not hmac.compare_digest(_tag(key, nonce, aad, ct), tag):
        raise ValueError("authentication failed")
    return chacha20_xor(key, 1, nonce, ct)


def derive_key(password, salt, n=SCRYPT_N, r=SCRYPT_R, p=SCRYPT_P):
    if isinstance(password, str):
        password = password.encode("utf-8")
    return hashlib.scrypt(password, salt=salt, n=n, r=r, p=p, dklen=32, maxmem=256 * r * n + (1 << 24))


def seal(secret, password, aad=b"FIZZY wallet v2"):
    """Encrypt a secret with a password. Returns a JSON-safe dict."""
    salt, nonce = os.urandom(32), os.urandom(12)
    key = derive_key(password, salt)
    return {"v": 2, "cipher": "chacha20-poly1305", "kdf": "scrypt",
            "n": SCRYPT_N, "r": SCRYPT_R, "p": SCRYPT_P,
            "salt": salt.hex(), "nonce": nonce.hex(), "ct": aead_encrypt(key, nonce, secret, aad).hex()}


def unseal(enc, password, aad=b"FIZZY wallet v2"):
    key = derive_key(password, bytes.fromhex(enc["salt"]), enc["n"], enc["r"], enc["p"])
    try:
        return aead_decrypt(key, bytes.fromhex(enc["nonce"]), bytes.fromhex(enc["ct"]), aad)
    except ValueError:
        raise ValueError("wrong password")


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()
