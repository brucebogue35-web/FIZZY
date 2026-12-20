"""Step 1: measure this machine's FIZZY hashrate and suggest GENESIS_DIFF.
Run on each test machine with the thread count you will really mine with.
Total H/s of all miners x BLOCK_TIME = GENESIS_DIFF for ~60s blocks (put it in params.py)."""
import argparse
import os
import threading
import time

import fizzyhash
import params as P

ap = argparse.ArgumentParser()
ap.add_argument("--threads", type=int, default=max(1, os.cpu_count() or 2))
ap.add_argument("--seconds", type=int, default=15)
a = ap.parse_args()
if not fizzyhash.NATIVE:
    raise SystemExit("native library missing - run build.bat / build.sh first")
counts = [0] * a.threads
end = time.time() + a.seconds


def work(i):
    while time.time() < end:
        fizzyhash.scan(bytes(80), 0, 8, bytes(32))   # impossible target: measures pure speed
        counts[i] += 8


ts = [threading.Thread(target=work, args=(i,)) for i in range(a.threads)]
t0 = time.time()
[t.start() for t in ts]
[t.join() for t in ts]
hps = sum(counts) / (time.time() - t0)
print("threads %d: %.0f H/s total (%.0f per thread)" % (a.threads, hps, hps / a.threads))
print("If this is your only miner: GENESIS_DIFF = %d" % int(hps * P.BLOCK_TIME))
print("With several machines, add their H/s together, multiply by %d, and set GENESIS_DIFF in params.py." % P.BLOCK_TIME)
