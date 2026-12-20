"""FIZZY CPU miner: multi-threaded (native code releases the GIL), talks to a node over HTTP."""
import argparse
import json
import os
import threading
import time
import urllib.request

import fizzy_cpu
import fizzyhash
import fizzyrx

BATCH = 32


def http(url, data=None):
    req = urllib.request.Request(url, data=json.dumps(data).encode() if data is not None else None,
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=15) as r:
            return json.loads(r.read())
    except urllib.error.HTTPError as e:
        return json.loads(e.read())


def mine_once(work, threads, max_seconds, algo="fizzy", vms=None, order=None):
    order = order or list(range(threads))
    hdr = bytes.fromhex(work["header"])
    target = bytes.fromhex(work["target"])
    stop = threading.Event()
    result = {}
    counts = [0] * threads
    deadline = time.time() + max_seconds

    def worker(i):
        fizzy_cpu.pin(order[i])
        nonce = i * BATCH
        while not stop.is_set() and time.time() < deadline and nonce < 2 ** 32:
            r = fizzyrx.scan(vms[i], hdr, nonce, BATCH, target) if algo == "rx" else fizzyhash.scan(hdr, nonce, BATCH, target)
            counts[i] += BATCH
            if r:
                result["nonce"], result["hash"] = r
                stop.set()
                return
            nonce += threads * BATCH

    ts = [threading.Thread(target=worker, args=(i,), daemon=True) for i in range(threads)]
    t0 = time.time()
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    return result, sum(counts) / max(time.time() - t0, 1e-9)


def _max_power_plan():
    """Built in, no extra step: CPU 100% min/max, aggressive boost, active cooling, no sleep (current plan, on AC)."""
    import subprocess
    for args in (("PROCTHROTTLEMIN", "100"), ("PROCTHROTTLEMAX", "100"), ("PERFBOOSTMODE", "2"),
                 ("SYSCOOLPOL", "1"), ("PERFEPP", "0")):
        subprocess.run(["powercfg", "/setacvalueindex", "SCHEME_CURRENT", "SUB_PROCESSOR"] + list(args),
                       capture_output=True, creationflags=0x08000000)
    subprocess.run(["powercfg", "/setacvalueindex", "SCHEME_CURRENT", "SUB_SLEEP", "STANDBYIDLE", "0"],
                   capture_output=True, creationflags=0x08000000)
    subprocess.run(["powercfg", "/setactive", "SCHEME_CURRENT"], capture_output=True, creationflags=0x08000000)


def boost_priority():
    """Max speed: high process priority, no sleep, and (Windows 11) opt out of power/efficiency throttling."""
    try:
        if os.name == "nt":
            import ctypes
            from ctypes import wintypes
            k = ctypes.windll.kernel32
            k.GetCurrentProcess.restype = wintypes.HANDLE
            h = k.GetCurrentProcess()
            k.SetPriorityClass(h, 0x80)                 # HIGH_PRIORITY_CLASS
            k.SetThreadExecutionState(0x80000001)       # ES_CONTINUOUS | ES_SYSTEM_REQUIRED: no sleep while mining

            class THROTTLE(ctypes.Structure):
                _fields_ = [("Version", wintypes.ULONG), ("ControlMask", wintypes.ULONG), ("StateMask", wintypes.ULONG)]
            _max_power_plan()
            st = THROTTLE(1, 1, 0)                      # EXECUTION_SPEED throttling forced OFF
            k.SetProcessInformation(h, 4, ctypes.byref(st), ctypes.sizeof(st))   # ProcessPowerThrottling
        else:
            os.nice(-5)
    except Exception:
        pass


def main():
    ap = argparse.ArgumentParser(description="FIZZY CPU miner")
    ap.add_argument("--node", default="http://127.0.0.1:8645")
    ap.add_argument("--address", required=True)
    ap.add_argument("--threads", type=int, default=0, help="0 = auto: the fastest thread count for this CPU, measured once")
    ap.add_argument("--retune", action="store_true", help="measure the fastest thread count again")
    ap.add_argument("--parent", type=int, default=0, help=argparse.SUPPRESS)
    ap.add_argument("--blocks", type=int, default=0, help="stop after N blocks found (0 = forever)")
    ap.add_argument("--algo", default="rx", choices=["rx", "fizzy"], help="rx = RandomX (rx/0), fizzy = FIZZYHASH")
    ap.add_argument("--slice", type=int, default=20, help="seconds per work/report cycle")
    a = ap.parse_args()
    from fizzy_node import check_law
    check_law()
    fizzy_cpu.watch_parent(a.parent)
    a.threads = min(a.threads, os.cpu_count() or a.threads)
    boost_priority()
    ncpu = max(1, os.cpu_count() or 2)
    build = a.threads or ncpu
    vms = None
    if a.algo == "rx":
        if not fizzyrx.NATIVE:
            raise SystemExit("RandomX library (fizzyrx.dll) not found next to the miner.")
        print("Preparing RandomX: building the 2 GiB dataset on %d threads, about 10-60 seconds..." % ncpu)
        t0 = time.time()
        fast = fizzyrx.init(True, ncpu)
        if not fast:
            raise SystemExit("RandomX FAST mode needs about 2.5 GB of free RAM and could not get it. Close other programs and try again (light mode is about 30x slower, so the miner will not use it).")
        vms = [fizzyrx.new_vm() for _ in range(build)]
        print("RandomX ready in %.0fs (FAST full-memory mode, large pages %s)" % (time.time() - t0, "on" if fizzyrx._L.rx_flags() & 1 else "off"))
    elif not fizzyhash.NATIVE:
        print("WARNING: native library not found, using slow Python hash. Run build.bat / build.sh first.")
    order = fizzy_cpu.layout()[0]
    if a.threads == 0:
        if a.algo == "rx":
            scan = lambda i, n: fizzyrx.scan(vms[i], bytes(80), 0, n, bytes(32))
        else:
            scan = lambda i, n: fizzyhash.scan(bytes(80), 0, n, bytes(32))
        if a.algo == "rx" or fizzyhash.NATIVE:
            a.threads, order = fizzy_cpu.best_threads(a.algo, scan, a.retune)
        else:
            a.threads = ncpu
    found = 0
    print("Mining FIZZY (%s) with %d threads to %s" % ("RandomX rx/0" if a.algo == "rx" else "FIZZYHASH", a.threads, a.address))
    while a.blocks == 0 or found < a.blocks:
        try:
            work = http("%s/work?address=%s&algo=%s" % (a.node, a.address, a.algo))
            if "error" in work:
                print("node error:", work["error"])
                return
            res, hps = mine_once(work, a.threads, a.slice, a.algo, vms, order)
            print("height %d diff %d  %.0f H/s" % (work["height"], work["diff"], hps))
            if res:
                hdr = bytearray.fromhex(work["header"])
                hdr[76:80] = res["nonce"].to_bytes(4, "little")
                r = http(a.node + "/submit", dict(height=work["height"], header=bytes(hdr).hex(), txs=work["txs"]))
                print("  block %s: %s" % ("ACCEPTED" if r.get("ok") else "rejected", r.get("msg")))
                found += 1 if r.get("ok") else 0
        except Exception as e:
            print("connection problem:", e)
            time.sleep(3)


if __name__ == "__main__":
    main()
