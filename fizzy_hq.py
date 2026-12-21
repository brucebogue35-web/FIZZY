"""FIZZY HQ: the full control dashboard (2.1).
Mining control (solo or pool), live hashrate, CPU/RAM, chain sync progress, pool stats, node/chain/peers,
wallet (balance, send, history), explorer search, mempool, earnings, security and logs - all on one screen.
Open http://127.0.0.1:8650/  (only this computer can reach it)."""
import ctypes
import json
import os
import sys
import threading
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import fizzy_minedash as MD          # reuses the proven node/miner process control
from fizzy_minedash import S, LOG, HERE, DASH_PORT, get, do_start, do_stop, status, ensure_node
import params as P

from fizzy_version import VERSION

HIST = []          # (time, H/s) samples for the chart, longer than the miner's own history
SEC = {"checked": 0}
POOL_FILE = os.path.join(HERE, "pool.txt")         # the pool URL the owner chose (Pool mode)
AUTO_FILE = os.path.join(HERE, "fizzy_auto.json")   # owner's start-up choices (not a program file)
AUTO_DEFAULT = dict(autostart=False, host_pool=False, mode="solo", algo="rx")
POOLP = {"proc": None}
POOLV = {"t": 0, "data": None, "url": ""}           # cached pool stats (fetched in the background, every 5 s)
LOCAL_POOL = "http://127.0.0.1:8655"


def auto():
    try:
        return dict(AUTO_DEFAULT, **json.load(open(AUTO_FILE)))
    except Exception:
        return dict(AUTO_DEFAULT)


def save_auto(**kw):
    a = auto()
    a.update({k: v for k, v in kw.items() if k in AUTO_DEFAULT})
    with open(AUTO_FILE, "w") as f:
        json.dump(a, f)
    return a


def pool_up(url=None, timeout=1.5):
    import urllib.request
    try:
        with urllib.request.urlopen((url or LOCAL_POOL) + "/pool/tip", timeout=timeout) as r:
            return "height" in json.loads(r.read())
    except Exception:
        return False


def ensure_pool():
    """Run this PC's pool hidden, as part of FIZZY HQ (it stops when HQ closes). Payouts are unlocked from HQ."""
    if pool_up():
        return True
    p = POOLP["proc"]
    if p and p.poll() is None:
        return False                                   # still starting
    import subprocess
    POOLP["proc"] = subprocess.Popen([sys.executable, "-u", "fizzy_pool.py", "--parent", str(os.getpid()), "--host",
                                      "0.0.0.0", "--password-stdin"], cwd=HERE, creationflags=MD.FLAGS,
                                     stdin=subprocess.PIPE, stdout=open(os.path.join(HERE, "pool.log"), "ab"),
                                     stderr=subprocess.STDOUT)
    try:
        POOLP["proc"].stdin.write(b"\n")              # no password yet: payouts wait until unlocked in HQ
        POOLP["proc"].stdin.close()
    except Exception:
        pass
    MD.log("POOL started on this PC (port 8655)")
    return False


def mining_pool_url(mode):
    if mode != "pool":
        return ""
    return pool_url() or (LOCAL_POOL if auto()["host_pool"] else "")


def miner_alive():
    p = S.get("miner_proc")
    return bool(p and p.poll() is None)


def startup():
    """Everything at once: node, this PC's pool (if hosted) and mining (if auto-start is on)."""
    a = auto()
    ensure_node()
    if a["host_pool"]:
        ensure_pool()
        for _ in range(30):
            if pool_up():
                break
            time.sleep(1)
    if a["autostart"]:
        url = mining_pool_url(a["mode"])
        if a["mode"] == "pool" and not url:
            MD.log("AUTO-START: pool mode but no pool address - mining solo")
        do_start(0, a["algo"], url)
        MD.log("AUTO-START: mining %s" % ("on pool " + url if url else "solo"))
    threading.Thread(target=watchdog, daemon=True).start()


def watchdog():
    """Keeps node, pool and miner running. If one stops, it is started again (the miner only if you did not press Stop)."""
    while True:
        time.sleep(10)
        try:
            if not MD.node_up():
                MD.log("WATCHDOG: node not answering - starting it")
                ensure_node()
            if auto()["host_pool"] and not pool_up(timeout=3):
                p = POOLP["proc"]
                if p and p.poll() is None:
                    POOLP["stuck"] = POOLP.get("stuck", 0) + 1
                    if POOLP["stuck"] >= 6:                # running but not answering for a minute: restart it
                        MD.log("WATCHDOG: pool not answering for 60s - restarting it")
                        p.kill()
                        POOLP["stuck"] = 0
                        ensure_pool()
                else:
                    MD.log("WATCHDOG: pool not answering - starting it")
                    ensure_pool()
            else:
                POOLP["stuck"] = 0
            want = S.get("want")
            if want and not miner_alive() and time.time() - S.get("want_t", 0) > 30:
                MD.log("WATCHDOG: miner stopped - starting it again")
                do_start(*want)
        except Exception as e:
            MD.log("watchdog problem: %s" % e)


def pool_url():
    try:
        u = open(POOL_FILE).read().strip()
        return u if u.startswith(("http://", "https://")) else ""
    except OSError:
        return ""


def _pool_fetch(url, addr):
    import urllib.request
    out = {"url": url}
    try:
        with urllib.request.urlopen(url + "/pool/stats", timeout=4) as r:
            st = json.loads(r.read())
        st.pop("payments", None)
        st["blocks"] = st.get("blocks", [])[:8]
        out["stats"] = st
        if addr:
            with urllib.request.urlopen(url + "/pool/miner/" + addr, timeout=4) as r:
                out["me"] = json.loads(r.read())
    except Exception as e:
        out["error"] = "pool not reachable" if "refused" in str(e).lower() or "timed out" in str(e).lower() else str(e)[:100]
    return out


def pool_view(addr):
    """Stats from the chosen pool (or from a pool running on this PC). Never slows the dashboard down."""
    url = (S.get("pool") if S.get("miner_proc") and S["miner_proc"].poll() is None else "") or pool_url()
    local = False
    if not url:
        url, local = LOCAL_POOL, True
    if time.time() - POOLV["t"] > 5 or POOLV["url"] != url:
        POOLV.update(t=time.time(), url=url)

        def run():
            d = _pool_fetch(url, addr)
            d["local"] = local
            if local and "error" in d:
                d = None                                   # no pool chosen and none on this PC: hide the panel data
            POOLV["data"] = d
        threading.Thread(target=run, daemon=True).start()
    return dict(POOLV["data"] or {}, chosen=pool_url())


# ---------- system load (no extra packages) ----------
class _Win:
    prev = None


def cpu_percent():
    try:
        if sys.platform == "win32":
            ft = [ctypes.c_ulonglong() for _ in range(3)]
            ctypes.windll.kernel32.GetSystemTimes(*[ctypes.byref(x) for x in ft])
            idle, kern, user = (x.value for x in ft)
            cur = (idle, kern + user)
        else:
            v = [int(x) for x in open("/proc/stat").readline().split()[1:]]
            cur = (v[3] + v[4], sum(v))
        prev, _Win.prev = _Win.prev, cur
        if not prev or cur[1] == prev[1]:
            return None
        return round(100.0 * (1 - (cur[0] - prev[0]) / (cur[1] - prev[1])), 1)
    except Exception:
        return None


def ram():
    try:
        if sys.platform == "win32":
            class MS(ctypes.Structure):
                _fields_ = [("len", ctypes.c_ulong), ("load", ctypes.c_ulong)] + \
                           [(n, ctypes.c_ulonglong) for n in ("tp", "ap", "tf", "af", "tv", "av", "ae")]
            m = MS(); m.len = ctypes.sizeof(MS)
            ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m))
            return dict(total=m.tp / 2 ** 30, used=(m.tp - m.ap) / 2 ** 30)
        d = {l.split(":")[0]: int(l.split()[1]) for l in open("/proc/meminfo")}
        return dict(total=d["MemTotal"] / 2 ** 20, used=(d["MemTotal"] - d["MemAvailable"]) / 2 ** 20)
    except Exception:
        return None


def security():
    """Wallet encryption + program integrity. The integrity hash runs at most once a minute."""
    out = {}
    try:
        w = json.load(open(os.path.join(HERE, "wallet.json")))
        out["wallet"] = "v2" if w.get("enc", {}).get("v") == 2 else ("v1" if "enc" in w else "none")
    except Exception:
        out["wallet"] = "missing"
    if time.time() - SEC["checked"] > 60:
        try:
            import io, contextlib
            import fizzy_verify as V
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                ok = V.check(quiet=True)
                sig = V.signer() if ok else None
            SEC.update(checked=time.time(), integrity=ok, signer=sig or "")
        except Exception:
            SEC.update(checked=time.time(), integrity=False, signer="")
    out.update(integrity=SEC.get("integrity"), signer=SEC.get("signer", ""),
               domain=P.TX_DOMAIN.decode(errors="replace").strip("\0"),
               cipher="ChaCha20-Poly1305 + scrypt N=2^17", sig="Ed25519")
    return out


def supply_at(h):
    total, done = 0, 0
    while done < h:
        era = done // P.HALVING
        n = min(h - done, (era + 1) * P.HALVING - done)
        total += n * (P.REWARD >> era)
        done += n
    return total / P.COIN


def chain_view(addr):
    from fizzy_node import unpack_header
    info = get("/info")
    h = info["height"]
    blocks = get("/blocks?from=%d&count=100" % max(1, h - 59)) if h else []
    rows, mytx = [], []
    for b in blocks:
        H = unpack_header(bytes.fromhex(b["header"]))
        cb = b["txs"][0]
        rows.append(dict(h=b["height"], hash=b["hash"], t=H["time"], diff=H["diff"],
                         algo="rx" if H["version"] == 2 else "fizzy", tx=len(b["txs"]) - 1,
                         to=cb.get("to", ""), reward=cb.get("amount", 0) / P.COIN, mine=cb.get("to") == addr))
        if addr and cb.get("dev_to") == addr:
            mytx.append(dict(h=b["height"], t=H["time"], kind="devfee", amount=cb["dev_amount"] / P.COIN, other=""))
        for t in b["txs"]:
            if addr and (t.get("to") == addr or t.get("from") == addr):
                mytx.append(dict(h=b["height"], t=H["time"], kind=t["type"],
                                 amount=t["amount"] / P.COIN * (-1 if t.get("from") == addr else 1),
                                 other=t.get("from") if t.get("to") == addr else t.get("to")))
    gaps = [rows[i]["t"] - rows[i - 1]["t"] for i in range(1, len(rows))]
    return dict(info=info, blocks=rows[::-1], mytx=mytx[::-1][:25], gaps=gaps[-40:],
                avg_gap=sum(gaps) / len(gaps) if gaps else 0, supply=supply_at(h),
                next_halving=P.HALVING - h % P.HALVING, mempool=get("/mempool")[:30])


def full():
    st = status()
    if st.get("mining"):
        HIST.append((int(time.time()), st["hps"]))
        del HIST[:-600]
    st["chart"] = HIST[-300:]
    import fizzy_miner
    cpus = os.cpu_count() or 2
    st["standard_threads"] = fizzy_miner.standard_threads(cpus)
    st["owner_threads"] = fizzy_miner.ThreadControl.saved() or st["standard_threads"]
    st["cpu"] = cpu_percent()
    st["ram"] = ram()
    st["security"] = security()
    st["version"] = VERSION
    try:
        st["sync"] = get("/syncstatus", timeout=2)
    except Exception:
        st["sync"] = None
    st["poolv"] = pool_view(st.get("address", ""))
    st["auto"] = auto()
    st["pool_hosted"] = dict(on=st["auto"]["host_pool"], up=pool_up(timeout=0.5))
    st["params"] = dict(tx_fee=P.TX_FEE_BP / 100, network=P.NETWORK, dev_fee=P.DEV_FEE_BP / 100, block_time=P.BLOCK_TIME, reward=P.REWARD / P.COIN, halving=P.HALVING, retarget=P.RETARGET,
                        min_fee=P.MIN_FEE / P.COIN, ticker=P.TICKER, rpc_port=P.RPC_PORT)
    try:
        st["chain"] = chain_view(st.get("address", ""))
    except Exception as e:
        st["chain"] = None
        st["chain_error"] = str(e)
    return st


def do_send(to, amount, password):
    import fizzy_wallet as W
    from fizzy_node import valid_address
    if not valid_address(to):
        return False, "bad address"
    from decimal import Decimal, InvalidOperation
    try:
        u = Decimal(amount.strip()) * P.COIN
    except InvalidOperation:
        return False, "bad amount"
    if u != u.to_integral_value() or u < P.MIN_AMOUNT:
        return False, "amount must be at least 0.005 FZY with at most 8 decimals"
    amt = int(u)
    wp = os.path.join(HERE, "wallet.json")
    if W.is_encrypted(wp) and not password:
        return False, "type your wallet password"          # never fall back to a console prompt (HQ would hang)
    try:
        w = W.load_wallet(wp, password) if W.is_encrypted(wp) else W.load_wallet(wp)
    except ValueError as e:
        return False, str(e)
    acct = get("/balance/" + w["address"])
    tx = W.make_tx(w, to, amt, P.tx_fee(amt), acct["pending_nonce"] + 1)
    w["secret"] = None
    r = W.call(MD.NODE_URL + "/tx", tx)
    MD.log("SEND %s FZY to %s: %s" % (amount, to[:14], "ok" if r.get("ok") else r.get("msg")))
    return bool(r.get("ok")), r.get("msg", "")


def search(q):
    q = q.strip()
    try:
        if q.isdigit():
            return dict(kind="block", data=get("/block/" + q))
        if q.startswith(P.ADDR_PREFIX):
            return dict(kind="address", data=get("/balance/" + q))
        for b in get("/blocks?from=%d&count=100" % max(1, get("/info")["height"] - 99)):
            if b["hash"].startswith(q.lower()):
                return dict(kind="block", data=b)
    except Exception:
        pass
    return dict(kind="none")


class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def send(self, data, code=200, ctype="application/json"):
        b = data if isinstance(data, bytes) else json.dumps(data).encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(b)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        try:
            self.wfile.write(b)
        except (ConnectionAbortedError, ConnectionResetError, BrokenPipeError):
            pass                     # the browser closed the page or reloaded: nothing to do

    def host_ok(self):
        return self.headers.get("Host", "").split(":")[0] in ("127.0.0.1", "localhost")

    def do_GET(self):
        if not self.host_ok():
            return self.send({"error": "forbidden"}, 403)
        path, _, qs = self.path.partition("?")
        if path == "/api/full":
            return self.send(full())
        if path == "/api/peers":
            return self.send(MD.netpeers())
        if path == "/api/search":
            from urllib.parse import parse_qs
            return self.send(search(parse_qs(qs).get("q", [""])[0]))
        if path in ("/", "/index.html"):
            return self.send(open(os.path.join(HERE, "fizzy_hq.html"), "rb").read(), 200, "text/html; charset=utf-8")
        self.send({"error": "unknown"}, 404)

    def do_POST(self):
        origin = self.headers.get("Origin", "")
        if not self.host_ok() or (origin and origin.split("//")[-1].split(":")[0] not in ("127.0.0.1", "localhost")):
            return self.send({"error": "forbidden"}, 403)
        try:
            n = int(self.headers.get("Content-Length", 0))
            body = json.loads(self.rfile.read(n)) if 0 < n < 65536 else {}
        except Exception:
            body = {}
        if self.path == "/api/start":
            mode = "pool" if body.get("mode") == "pool" else "solo"
            pool = mining_pool_url(mode)
            if mode == "pool" and not pool:
                return self.send({"ok": False, "msg": "Type the pool address, or tick Host my pool"})
            save_auto(mode=mode, algo="fizzy" if body.get("algo") == "fizzy" else "rx")
            threading.Thread(target=do_start, args=(body.get("threads", 0), body.get("algo", "rx"), pool), daemon=True).start()
            return self.send({"ok": True})
        if self.path == "/api/auto":
            kw = {k: bool(body[k]) for k in ("autostart", "host_pool") if k in body}
            a = save_auto(**kw)
            if a["host_pool"]:
                threading.Thread(target=ensure_pool, daemon=True).start()
            elif POOLP["proc"] and POOLP["proc"].poll() is None:
                POOLP["proc"].terminate()
                MD.log("POOL stopped (Host my pool off)")
            MD.log("SETTINGS auto-start %s, host pool %s" % ("on" if a["autostart"] else "off", "on" if a["host_pool"] else "off"))
            return self.send({"ok": True, "auto": a})
        if self.path == "/api/poolunlock":
            try:
                import fizzy_wallet as W
                r = W.call(LOCAL_POOL + "/pool/unlock", {"password": str(body.get("password", ""))})
                POOLV.update(t=0)
                MD.log("POOL payouts %s" % ("unlocked" if r.get("ok") else "not unlocked: " + str(r.get("msg"))))
                return self.send({"ok": bool(r.get("ok")), "msg": r.get("msg", "")})
            except Exception as e:
                return self.send({"ok": False, "msg": "pool not running on this PC"})
        if self.path == "/api/pool":
            u = str(body.get("url", "")).strip().rstrip("/")
            if u and not u.startswith(("http://", "https://")):
                u = "http://" + u
            if u and (len(u) > 200 or any(c in u for c in " \r\n\t\"'<>`\\")):
                return self.send({"ok": False, "msg": "bad address"})
            with open(POOL_FILE, "w") as f:
                f.write(u)
            POOLV.update(t=0, data=None)
            MD.log("POOL set to %s" % (u or "none (solo)"))
            return self.send({"ok": True, "url": u})
        if self.path == "/api/stop":
            do_stop()
            return self.send({"ok": True})
        if self.path == "/api/node":
            threading.Thread(target=ensure_node, daemon=True).start()
            return self.send({"ok": True})
        if self.path == "/api/threads":
            try:
                n = max(1, min(os.cpu_count() or 2, int(body.get("threads", 0))))
            except (TypeError, ValueError):
                return self.send({"ok": False, "msg": "bad number"})
            import fizzy_miner
            with open(fizzy_miner.CONTROL_FILE, "w") as f:
                json.dump({"threads": n}, f)
            MD.log("THREADS set to %d by owner%s" % (n, "" if S.get("miner_proc") and S["miner_proc"].poll() is None
                                                     else " (used when mining starts)"))
            return self.send({"ok": True, "threads": n})
        if self.path == "/api/send":
            ok, msg = do_send(str(body.get("to", "")), str(body.get("amount", "")), str(body.get("password", "")))
            return self.send({"ok": ok, "msg": msg})
        if self.path == "/api/addpeer":
            try:
                import fizzy_wallet as W
                r = W.call(MD.NODE_URL + "/addpeer", {"peer": str(body.get("peer", ""))})
                return self.send({"ok": bool(r.get("ok"))})
            except Exception as e:
                return self.send({"ok": False, "msg": str(e)})
        self.send({"error": "unknown"}, 404)


def main():
    from fizzy_node import check_law
    check_law()
    try:
        srv = ThreadingHTTPServer(("127.0.0.1", DASH_PORT), H)
    except OSError:
        print("A dashboard is already running - opening it.")
        webbrowser.open("http://127.0.0.1:%d/" % DASH_PORT)
        return
    print("FIZZY HQ: http://127.0.0.1:%d/" % DASH_PORT)
    print("Keep this window open. Close it to stop the dashboard, the node and the miner.")
    threading.Thread(target=startup, daemon=True).start()
    if "--no-browser" not in sys.argv:
        threading.Timer(1.5, lambda: webbrowser.open("http://127.0.0.1:%d/" % DASH_PORT)).start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        do_stop()
        for n in (S["node_proc"], POOLP["proc"]):
            if n and n.poll() is None:
                n.terminate()


if __name__ == "__main__":
    main()
