"""FIZZYHASH v1: pure-Python reference + fast native loader (ctypes)."""
import ctypes
import hashlib
import os
import struct
import sys

M = (1 << 64) - 1
PAD_WORDS = 1 << 18
MASK = PAD_WORDS - 1
ROUNDS = 65536


def _rotl(x, n):
    return ((x << n) | (x >> (64 - n))) & M


def hash_py(hdr):
    """Reference implementation. hdr = 80 bytes. Returns 32 bytes."""
    assert len(hdr) == 80
    seed = hashlib.sha256(hdr).digest()
    a0, a1, a2, a3 = struct.unpack("<4Q", seed)
    sm = a0 ^ _rotl(a1, 21) ^ _rotl(a2, 42) ^ _rotl(a3, 5)
    pad = [0] * PAD_WORDS
    for i in range(PAD_WORDS):
        sm = (sm + 0x9E3779B97F4A7C15) & M
        z = sm
        z = ((z ^ (z >> 30)) * 0xBF58476D1CE4E5B9) & M
        z = ((z ^ (z >> 27)) * 0x94D049BB133111EB) & M
        pad[i] = z ^ (z >> 31)
    for r in range(ROUNDS):
        idx = a0 & MASK
        v = pad[idx]
        t = v & 3
        if t == 0:
            a1 = ((a1 ^ v) * 0x9E3779B97F4A7C15) & M
        elif t == 1:
            a1 = _rotl((a1 + v) & M, 13)
        elif t == 2:
            a1 = a1 ^ (v >> 7) ^ _rotl(a2, 29)
        else:
            a1 = (a1 * (v | 1)) & M
        a2 = (a2 + (a1 ^ _rotl(v, 23))) & M
        a3 = (_rotl(a3 ^ a2, 31) + r) & M
        a0 = ((_rotl(a0, 7) ^ a3) + a1) & M
        pad[idx] = v ^ a1 ^ a3
    f = [0, 0, 0, 0]
    for i in range(PAD_WORDS):
        f[i & 3] ^= pad[i]
    return hashlib.sha256(struct.pack("<8Q", a0, a1, a2, a3, *f)).digest()


def _load_native():
    here = os.path.dirname(os.path.abspath(__file__))
    names = ["fizzyhash.dll"] if sys.platform == "win32" else (
        ["libfizzyhash.dylib"] if sys.platform == "darwin" else ["libfizzyhash.so"])
    for n in names:
        p = os.path.join(here, n)
        if os.path.exists(p):
            try:
                lib = ctypes.CDLL(p)
                lib.fizzy_hash.argtypes = [ctypes.c_char_p, ctypes.c_char_p]
                lib.fizzy_hash.restype = None
                lib.fizzy_scan.argtypes = [ctypes.c_char_p, ctypes.c_uint32, ctypes.c_uint32,
                                           ctypes.c_char_p, ctypes.POINTER(ctypes.c_uint32),
                                           ctypes.c_char_p]
                lib.fizzy_scan.restype = ctypes.c_int
                return lib
            except OSError:
                pass
    return None


_lib = _load_native()
NATIVE = _lib is not None


def fizzy_hash(hdr):
    if _lib:
        out = ctypes.create_string_buffer(32)
        _lib.fizzy_hash(hdr, out)
        return out.raw
    return hash_py(hdr)


def scan(hdr, start, count, target):
    """Try nonces [start, start+count). Returns (nonce, hash) or None. target = 32 bytes big-endian."""
    if _lib:
        nonce = ctypes.c_uint32()
        out = ctypes.create_string_buffer(32)
        if _lib.fizzy_scan(hdr, start & 0xFFFFFFFF, count, target, ctypes.byref(nonce), out):
            return nonce.value, out.raw
        return None
    for i in range(count):
        n = (start + i) & 0xFFFFFFFF
        h = hash_py(hdr[:76] + struct.pack("<I", n))
        if h <= target:
            return n, h
    return None
