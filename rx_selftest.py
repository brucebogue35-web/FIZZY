"""RandomX self-test. Step 1: official test vector. Step 2: FAST mode (2 GiB dataset) on all threads, real H/s."""
import ctypes
import os
import subprocess
import sys
import threading
import time

import fizzyrx


def stage_vector():
    if not fizzyrx.NATIVE:
        sys.exit("FAIL: fizzyrx.dll not found or could not be loaded")
    L = fizzyrx._L
    key = b"test key 000"
    if L.rx_init(key, len(key), 0) != 0:
        sys.exit("FAIL: could not allocate RandomX memory")
    vm = fizzyrx.new_vm()
    out = ctypes.create_string_buffer(32)
    L.rx_hash(vm, b"This is a test", 14, out)
    ok = out.raw.hex() == "639183aae1bf4c9a35884cb46b09cad9175f04efd7684e7262a0ac1c2f0b4e3f"
    print("RandomX official test vector:", "PASS" if ok else "FAIL (%s)" % out.raw.hex())
    sys.exit(0 if ok else 1)


def stage_fast():
    n = max(1, os.cpu_count() or 2)
    print("\nFAST mode test: building the 2 GiB dataset on %d threads (10-60 s)..." % n)
    t0 = time.time()
    if not fizzyrx.init(True, n):
        sys.exit("FAST mode FAILED: not enough free RAM (needs about 2.5 GB). Close other programs and run again.")
    L = fizzyrx._L
    print("Dataset ready in %.0f s, large pages %s" % (time.time() - t0, "on" if L.rx_flags() & 1 else "off"))
    vms = [fizzyrx.new_vm() for _ in range(n)]
    counts = [0] * n
    end = time.time() + 10

    def w(i):
        while time.time() < end:
            fizzyrx.scan(vms[i], bytes(80), 0, 8, bytes(32))
            counts[i] += 8
    ts = [threading.Thread(target=w, args=(i,)) for i in range(n)]
    t1 = time.time()
    [x.start() for x in ts]
    [x.join() for x in ts]
    hs = sum(counts) / (time.time() - t1)
    print("FAST mode, %d threads: %.0f H/s (%.2f kH/s)" % (n, hs, hs / 1000))


if len(sys.argv) > 1 and sys.argv[1] == "vector":
    stage_vector()
elif len(sys.argv) > 1 and sys.argv[1] == "fast":
    stage_fast()
else:
    r = subprocess.run([sys.executable, __file__, "vector"])
    if r.returncode != 0:
        sys.exit(1)
    subprocess.run([sys.executable, __file__, "fast"])
