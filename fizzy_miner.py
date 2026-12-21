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
CONTROL_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "miner_threads.json")


class ThreadControl:
    """The owner's thread counter. Raised or lowered live from FIZZY HQ (writes miner_threads.json)
    or by pressing + / - in the miner window. Always between 1 and all CPU threads. Remembered for next time."""

    def __init__(self, ncpu, start):
        self.ncpu = ncpu
        self.value = self._clamp(start)
        self.mtime = 0
        self.save()

    def _clamp(self, v):
        return max(1, min(self.ncpu, int(v)))

    def save(self):
        try:
            with open(CONTROL_FILE, "w") as f:
                json.dump({"threads": self.value}, f)
            self.mtime = os.path.getmtime(CONTROL_FILE)
        except OSError:
            pass

    @staticmethod
    def saved():
        try:
            return int(json.load(open(CONTROL_FILE))["threads"])
        except Exception:
            return 0

    def poll(self):
        """Returns True when the owner changed the thread count."""
        new = self.value
        try:
            if os.name == "nt":
                import msvcrt
                while msvcrt.kbhit():
                    k = msvcrt.getwch()
                    if k in "+=":
                        new += 1
                    elif k in "-_":
                        new -= 1
        except Exception:
            pass
        if new == self.value:
            try:
                m = os.path.getmtime(CONTROL_FILE)
                if m != self.mtime:
                    self.mtime = m
                    new = int(json.load(open(CONTROL_FILE))["threads"])
            except Exception:
                pass
        new = self._clamp(new)
        if new != self.value:
            self.value = new
            self.save()
            print("Threads now %d of %d (set by owner)" % (new, self.ncpu), flush=True)
            return True
        return False


def http(url, data=None):
    req = urllib.request.Request(url, data=json.dumps(data).encode() if data is not None else None,
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=15) as r:
            return json.loads(r.read())
    except urllib.error.HTTPError as e:
        return json.loads(e.read())


def mine_once(work, threads, max_seconds, algo="fizzy", vms=None, order=None, control=None):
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
    while any(t.is_alive() for t in ts):
        for t in ts:
            t.join(0.25)
        if control and control.poll():          # owner changed the thread count: restart this round with it
            stop.set()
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
    """Max speed: no sleep, max power plan, and (Windows 11) opt out of power/efficiency throttling.
    v14.1: handles are now passed as real 64-bit HANDLEs. Before, Windows rejected these calls without any error,
    so a miner started hidden by FIZZY HQ was power-throttled and only about 4 of its threads did any work."""
    try:
        if os.name == "nt":
            import ctypes
            from ctypes import wintypes
            k = ctypes.windll.kernel32
            k.GetCurrentProcess.restype = wintypes.HANDLE
            k.SetPriorityClass.argtypes = [wintypes.HANDLE, wintypes.DWORD]
            k.SetThreadExecutionState.argtypes = [wintypes.DWORD]
            k.SetProcessInformation.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
            h = k.GetCurrentProcess()
            # Normal priority on purpose: at HIGH, 14 busy threads starve FIZZY HQ and the node (tested 21 Dec 2026).
            k.SetThreadExecutionState(0x80000001)                 # ES_CONTINUOUS | ES_SYSTEM_REQUIRED: no sleep while mining

            class THROTTLE(ctypes.Structure):
                _fields_ = [("Version", wintypes.ULONG), ("ControlMask", wintypes.ULONG), ("StateMask", wintypes.ULONG)]
            _max_power_plan()
            st = THROTTLE(1, 1 | 4, 0)                            # EXECUTION_SPEED + timer throttling forced OFF
            ok_thr = k.SetProcessInformation(h, 4, ctypes.byref(st), ctypes.sizeof(st))   # ProcessPowerThrottling
            print("Max speed: power throttling off %s" % ("yes" if ok_thr else "FAILED"), flush=True)
        else:
            os.nice(-5)
    except Exception as e:
        print("Max speed setup problem:", e, flush=True)


def standard_threads(ncpu):
    """FIZZY standard thread count: all logical CPU threads minus 2 (at least 1)."""
    return max(1, ncpu - 2)


def main():
    ap = argparse.ArgumentParser(description="FIZZY CPU miner")
    ap.add_argument("--node", default="http://127.0.0.1:8645")
    ap.add_argument("--address", required=True)
    ap.add_argument("--threads", type=int, default=0, help="0 = standard: all CPU threads minus 2 (FIZZY rule)")
    ap.add_argument("--retune", action="store_true", help=argparse.SUPPRESS)      # kept so old launchers still work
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
    build = ncpu                           # one RandomX VM per CPU thread, so the owner can raise threads live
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
        if ThreadControl.saved():          # the owner's last setting
            a.threads = ThreadControl.saved()
            print("Using %d threads (your saved setting; standard is %d)" % (min(a.threads, ncpu), standard_threads(ncpu)), flush=True)
        else:                              # FIZZY standard: every miner uses all CPU threads minus 2
            a.threads = standard_threads(ncpu)
            print("Using %d threads (FIZZY standard: all %d CPU threads minus 2)" % (a.threads, ncpu), flush=True)
    control = ThreadControl(ncpu, a.threads)
    a.threads = control.value
    print("Thread counter: press + or - in this window (or use FIZZY HQ) to raise or lower threads, 1 to %d." % ncpu, flush=True)
    found = 0
    print("Mining FIZZY (%s) with %d threads to %s" % ("RandomX rx/0" if a.algo == "rx" else "FIZZYHASH", a.threads, a.address))
    while a.blocks == 0 or found < a.blocks:
        try:
            work = http("%s/work?address=%s&algo=%s" % (a.node, a.address, a.algo))
            if "error" in work:
                print("node error:", work["error"])
                return
            res, hps = mine_once(work, control.value, a.slice, a.algo, vms, order, control)
            print("height %d diff %d  %.0f H/s  threads %d" % (work["height"], work["diff"], hps, control.value))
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
