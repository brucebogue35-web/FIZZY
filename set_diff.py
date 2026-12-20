"""Set the start difficulty of both algorithms from hashrate (target: one block per BLOCK_TIME per algorithm).
  python set_diff.py auto                 (measure FIZZYHASH and RandomX on this computer, ~1 minute)
  python set_diff.py FIZZY_HS [RX_HS]     (combined H/s of all your miners, per algorithm)
Deletes fizzy_data (changing difficulty rules means a fresh chain)."""
import os
import re
import shutil
import sys
import threading
import time

import params as P


def run_threads(n, fn, secs):
    counts, end = [0] * n, time.time() + secs

    def work(i):
        fn(i, counts, end)
    ts = [threading.Thread(target=work, args=(i,)) for i in range(n)]
    t0 = time.time()
    [t.start() for t in ts]
    [t.join() for t in ts]
    return sum(counts) / (time.time() - t0)


def measure_fizzy(secs=8):
    import fizzyhash
    if not fizzyhash.NATIVE:
        sys.exit("native library missing - build first")
    n = max(1, os.cpu_count() or 2)

    def fn(i, counts, end):
        while time.time() < end:
            fizzyhash.scan(bytes(80), 0, 4, bytes(32))
            counts[i] += 4
    return run_threads(n, fn, secs)


def measure_rx(secs=10):
    import fizzyrx
    if not fizzyrx.NATIVE:
        sys.exit("RandomX library missing (fizzyrx.dll)")
    n = max(1, os.cpu_count() or 2)
    print("Preparing RandomX dataset...")
    fizzyrx.init(True, n)
    vms = [fizzyrx.new_vm() for _ in range(n)]

    def fn(i, counts, end):
        while time.time() < end:
            fizzyrx.scan(vms[i], bytes(80), 0, 8, bytes(32))
            counts[i] += 8
    return run_threads(n, fn, secs)


if "--new-chain" not in sys.argv:
    sys.exit("Stopped, nothing changed. The starting difficulty is part of FIZZY's genesis block: changing it makes a NEW coin "
             "that cannot sync with other FIZZY computers, and deletes fizzy_data. If you really want that, add --new-chain")
sys.argv.remove("--new-chain")
try:
    if sys.argv[1] == "auto":
        print("Measuring FIZZYHASH...")
        fhs = measure_fizzy()
        print("  %.0f H/s" % fhs)
        rhs = measure_rx()
        print("  RandomX %.0f H/s" % rhs)
    else:
        fhs = float(sys.argv[1])
        rhs = float(sys.argv[2]) if len(sys.argv) > 2 else None
    assert fhs > 0 and (rhs is None or rhs > 0)
except SystemExit:
    raise
except Exception:
    sys.exit("usage: python set_diff.py auto | python set_diff.py FIZZY_HS [RX_HS]")
src = open("params.py").read()
msg = []
for name, hs in (("FIZZY_GENESIS_DIFF", fhs), ("FIZZY_GENESIS_DIFF_RX", rhs)):
    if hs is None:
        continue
    diff = max(1, int(hs * P.BLOCK_TIME))
    new = re.sub(r'("%s", ")\d+(")' % name, r"\g<1>%d\g<2>" % diff, src)
    if new == src and str(diff) not in src:
        sys.exit("could not find %s in params.py" % name)
    src = new
    msg.append("%s = %d (%.0f H/s x %d s)" % (name, diff, hs, P.BLOCK_TIME))
open("params.py", "w").write(src)
shutil.rmtree("fizzy_data", ignore_errors=True)
print("Set " + "; ".join(msg) + ". Old chain data deleted.")
