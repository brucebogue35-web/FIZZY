"""FIZZY HQ: the full control dashboard (v12).
Mining control, live hashrate, CPU/RAM, node/chain/peers, wallet (balance, send, history), explorer search,
mempool, earnings estimates, security status and logs - all on one page.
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

HIST = []          # (time, H/s) samples for the chart, longer than the miner's own history
SEC = {"checked": 0}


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
    try:
        w = W.load_wallet(os.path.join(HERE, "wallet.json"), password if password else None) \
            if W.is_encrypted(os.path.join(HERE, "wallet.json")) else W.load_wallet(os.path.join(HERE, "wallet.json"))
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
        self.wfile.write(b)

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
            threading.Thread(target=do_start, args=(body.get("threads", 0), body.get("algo", "rx")), daemon=True).start()
            return self.send({"ok": True})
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
    threading.Thread(target=ensure_node, daemon=True).start()
    if "--no-browser" not in sys.argv:
        threading.Timer(1.5, lambda: webbrowser.open("http://127.0.0.1:%d/" % DASH_PORT)).start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        do_stop()
        n = S["node_proc"]
        if n and n.poll() is None:
            n.terminate()


if __name__ == "__main__":
    main()
