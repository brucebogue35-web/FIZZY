"""CPU layout, thread pinning and auto-tuning for the FIZZY miner (v11)."""
import ctypes
import json
import os
import struct
import sys
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
TUNE_FILE = os.path.join(HERE, "tuned.json")


def _windows_cores():
    """[(efficiency_class, [logical cpu, ...]), ...], one entry per physical core."""
    k = ctypes.windll.kernel32
    size = ctypes.c_ulong(0)
    k.GetLogicalProcessorInformationEx(0, None, ctypes.byref(size))
    buf = ctypes.create_string_buffer(size.value)
    if not k.GetLogicalProcessorInformationEx(0, buf, ctypes.byref(size)):
        return []
    raw, off, cores = buf.raw[:size.value], 0, []
    while off + 48 <= len(raw):
        rel, sz = struct.unpack_from("<II", raw, off)
        if rel == 0:
            eff = raw[off + 9]
            mask, group = struct.unpack_from("<QH", raw, off + 32)
            if group == 0:
                cores.append((eff, [b for b in range(64) if mask >> b & 1]))
        if not sz:
            break
        off += sz
    return cores


def layout():
    """(order, counts): logical CPUs best-first (fast cores, slow cores, then hyperthreads), and thread counts to try."""
    n = max(1, os.cpu_count() or 2)
    cores = []
    if sys.platform == "win32":
        try:
            cores = _windows_cores()
        except Exception:
            cores = []
    if not cores or sorted(c for _, l in cores for c in l) != list(range(n)):
        return list(range(n)), sorted({max(1, n // 2), max(1, n * 3 // 4), n})
    cores.sort(key=lambda c: -c[0])
    order = [l[0] for _, l in cores] + [x for _, l in cores for x in l[1:]]
    top = max(e for e, _ in cores)
    fast = sum(1 for e, _ in cores if e == top)
    phys = len(cores)
    counts = {fast, phys, phys + (n - phys) // 3, phys + (n - phys) * 2 // 3, n}
    return order, sorted(c for c in counts if 1 <= c <= n)


def pin(cpu):
    """Pin the calling thread to one CPU (normal priority, so HQ and the node stay responsive), with Windows power throttling off for it.
    v14.1: handles passed as real 64-bit HANDLEs (the priority call used to fail without any error)."""
    try:
        if sys.platform == "win32":
            from ctypes import wintypes
            k = ctypes.windll.kernel32
            k.GetCurrentThread.restype = wintypes.HANDLE
            k.SetThreadAffinityMask.argtypes = [wintypes.HANDLE, ctypes.c_size_t]
            k.SetThreadAffinityMask.restype = ctypes.c_size_t
            k.SetThreadInformation.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
            t = k.GetCurrentThread()
            k.SetThreadAffinityMask(t, 1 << cpu)

            class THROTTLE(ctypes.Structure):
                _fields_ = [("Version", wintypes.ULONG), ("ControlMask", wintypes.ULONG), ("StateMask", wintypes.ULONG)]
            st = THROTTLE(1, 1, 0)                                # THREAD_POWER_THROTTLING_EXECUTION_SPEED forced OFF
            k.SetThreadInformation(t, 3, ctypes.byref(st), ctypes.sizeof(st))   # ThreadPowerThrottling
        elif hasattr(os, "sched_setaffinity"):
            avail = sorted(os.sched_getaffinity(0))
            os.sched_setaffinity(0, {avail[cpu % len(avail)]})
    except Exception:
        pass


def measure(scan, order, threads, seconds):
    counts = [0] * threads
    end = time.time() + seconds

    def work(i):
        pin(order[i])
        while time.time() < end:
            scan(i, 16)
            counts[i] += 16
    ts = [threading.Thread(target=work, args=(i,), daemon=True) for i in range(threads)]
    t0 = time.time()
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    return sum(counts) / (time.time() - t0)


def best_threads(algo, scan, retune=False, seconds=6):
    """Fastest thread count for this algorithm on this CPU. Measured once, then remembered in tuned.json."""
    order, counts = layout()
    n = max(1, os.cpu_count() or 2)
    saved = {}
    try:
        saved = json.load(open(TUNE_FILE))
    except Exception:
        pass
    s = saved.get(algo)
    if s and not retune and s.get("cpus") == n and 1 <= s.get("threads", 0) <= n:
        print("Using %d threads (fastest when tuned: %.0f H/s)" % (s["threads"], s["hps"]), flush=True)
        return s["threads"], order
    print("Finding the fastest setting for this CPU. Once only, about %d seconds..." % (len(counts) * (seconds + 1)), flush=True)
    measure(scan, order, n, 2)                      # warm up
    res = {}
    for c in counts:
        res[c] = measure(scan, order, c, seconds)
        print("  %2d threads: %7.0f H/s" % (c, res[c]), flush=True)
    best = max(res, key=res.get)
    if best != n:                                   # confirm before giving up threads (noise, turbo)
        a, b = measure(scan, order, n, seconds), measure(scan, order, best, seconds)
        res[n], res[best] = (res[n] + a) / 2, (res[best] + b) / 2
        if res[best] < res[n] * 1.03:
            best = n
    gain = (res[best] / res[n] - 1) * 100
    print("Fastest: %d threads, %.0f H/s%s" % (best, res[best], " (+%.0f%% over all %d threads)" % (gain, n) if best != n else " (all threads)"), flush=True)
    saved[algo] = dict(threads=best, hps=res[best], cpus=n)
    try:
        json.dump(saved, open(TUNE_FILE, "w"), indent=1)
    except OSError:
        pass
    return best, order


def watch_parent(pid):
    """Exit this process as soon as process `pid` (the dashboard) is gone, so nothing keeps running hidden."""
    if not pid:
        return

    def loop():
        if sys.platform == "win32":
            from ctypes import wintypes
            k = ctypes.windll.kernel32
            k.OpenProcess.restype = wintypes.HANDLE
            k.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
            h = k.OpenProcess(0x00100000, False, pid)
            if h:
                k.WaitForSingleObject(h, 0xFFFFFFFF)
        else:
            while os.getppid() == pid:
                time.sleep(1)
        os._exit(0)
    threading.Thread(target=loop, daemon=True).start()
