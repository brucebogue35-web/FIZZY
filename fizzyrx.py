"""RandomX (rx/0) for FIZZY: ctypes loader. One shared cache/dataset per process, one VM per thread."""
import ctypes
import os
import sys
import threading

import params as P

NATIVE = False
_L = None
_lock = threading.Lock()
_light_lock = threading.Lock()
_fast = False


def _load():
    global _L, NATIVE
    here = os.path.dirname(os.path.abspath(__file__))
    name = "fizzyrx.dll" if sys.platform == "win32" else ("libfizzyrx.dylib" if sys.platform == "darwin" else "libfizzyrx.so")
    p = os.path.join(here, name)
    if not os.path.exists(p):
        return
    try:
        L = ctypes.CDLL(p)
        L.rx_init.argtypes = [ctypes.c_char_p, ctypes.c_int, ctypes.c_int]
        L.rx_vm_new.restype = ctypes.c_void_p
        L.rx_vm_new.argtypes = [ctypes.c_int]
        L.rx_vm_free.argtypes = [ctypes.c_void_p]
        L.rx_hash.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p]
        L.rx_scan.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_uint32, ctypes.c_uint32, ctypes.c_char_p,
                              ctypes.POINTER(ctypes.c_uint32), ctypes.c_char_p]
        L.rx_dataset_items.restype = ctypes.c_uint64
        L.rx_dataset_init.argtypes = [ctypes.c_uint64, ctypes.c_uint64]
        _L, NATIVE = L, True
    except OSError:
        pass


_load()


def init(fast=False, threads=1, key=None, progress=None):
    """Allocate cache (and the 2 GiB dataset when fast=True) for `key`. Returns True when fast mode is active."""
    global _fast
    if not NATIVE:
        raise RuntimeError("RandomX library (fizzyrx.dll / libfizzyrx.so) not found")
    key = P.RX_KEY if key is None else key
    with _lock:
        if _L.rx_init(key, len(key), 1 if fast else 0) != 0:
            if fast:                       # not enough memory for the dataset: fall back to light mode
                return init(False, threads, key)
            raise RuntimeError("RandomX could not allocate memory")
        if fast:
            n = _L.rx_dataset_items()
            threads = max(1, threads)
            chunk = n // threads
            ts = []
            for i in range(threads):
                a = i * chunk
                c = chunk if i < threads - 1 else n - a
                ts.append(threading.Thread(target=_L.rx_dataset_init, args=(a, c)))
            for t in ts:
                t.start()
            for t in ts:
                t.join()
            _fast = True
    return _fast


def new_vm():
    vm = _L.rx_vm_new(1 if _fast else 0)
    if not vm:
        raise RuntimeError("RandomX could not create a VM (out of memory?)")
    return vm


def scan(vm, hdr, start, count, target):
    n = ctypes.c_uint32()
    out = ctypes.create_string_buffer(32)
    if _L.rx_scan(vm, hdr, start, count, target, ctypes.byref(n), out):
        return n.value, out.raw
    return None


_free_vms = []                             # light VMs not in use right now (reused, never leaked)


def light_hash(hdr):
    """Verification hash for the node (light mode, ~256 MiB cache shared by all VMs, slower per hash).
    v2.1: a small pool of light VMs instead of one shared VM, so a syncing node or a pool checks many
    RandomX hashes at once on several CPU threads. Each VM is reused, so short-lived threads do not leak memory."""
    with _light_lock:
        vm = _free_vms.pop() if _free_vms else None
        if vm is None:
            init(False)                    # no-op when already initialised
            vm = _L.rx_vm_new(0)           # always a light VM here, even in a process that also has the dataset
            if not vm:
                raise RuntimeError("RandomX could not create a VM (out of memory?)")
    try:
        out = ctypes.create_string_buffer(32)
        _L.rx_hash(vm, hdr, len(hdr), out)
        return out.raw
    finally:
        with _light_lock:
            _free_vms.append(vm)
