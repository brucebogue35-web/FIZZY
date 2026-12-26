"""FIZZY mining dashboard: a local web page with Start miner / Stop miner buttons.
Runs the real node and the real miner (fizzy_node.py, fizzy_miner.py) as child processes.
Open http://127.0.0.1:8650/  (only this computer can reach it)."""
import fizzy_guard as G
import collections
import json
import os
import subprocess
import sys
import threading
import time
import urllib.request
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
os.chdir(HERE)
sys.path.insert(0, HERE)
import params as P
import fizzy_notice

DASH_PORT = 8650
NODE_URL = "http://127.0.0.1:%d" % P.RPC_PORT
FLAGS = getattr(subprocess, "CREATE_NO_WINDOW", 0)

S = dict(speedmode="", phase="idle", msg="", node_proc=None, miner_proc=None, threads=0, hps=0.0, hist=[], found=0,
         rejected=0, since=0, work_h=0, work_diff=0, last_ok=0, pool="", shares_ok=0, shares_bad=0, shares_stale=0,
         share_diff=0, fresh=0)
LOG = collections.deque(maxlen=60)
LOCK = threading.Lock()


def log(s):
    LOG.append(time.strftime("%H:%M:%S ") + s)


def get(path, timeout=3):
    with urllib.request.urlopen(NODE_URL + path, timeout=timeout) as r:
        return json.loads(r.read())


def netpeers():
    """Live list of connected nodes from our node (refreshed by the node every 3 seconds)."""
    try:
        return get("/netpeers", timeout=2)
    except Exception as e:
        return {"error": "node not running" if "refused" in str(e).lower() else str(e)[:120], "peers": []}


def node_up():
    try:
        get("/info", 1.5)
        return True
    except Exception:
        return False


def run(args):
    return subprocess.run([sys.executable] + args, cwd=HERE, creationflags=FLAGS, capture_output=True, text=True)


def address():
    if not os.path.exists("wallet.json"):
        run(["fizzy_wallet.py", "new", "--plain"])   # no console here; START FIZZY.bat makes an encrypted one first
    return json.load(open("wallet.json"))["address"]


def ensure_node():
    if node_up():
        return True
    # The starting difficulty is part of the genesis block: it comes from params.py and is the same on every computer.
    S["phase"] = "starting node"
    peers = open("peers.txt").read().split() if os.path.exists("peers.txt") else []
    # always listen on all interfaces so other FIZZY nodes can connect in (seeds are added by the node itself)
    cmd = [sys.executable, "-u", "fizzy_node.py", "--parent", str(os.getpid()), "--host", "0.0.0.0"]
    if peers:
        cmd += ["--peers"] + peers
    S["node_proc"] = subprocess.Popen(cmd, cwd=HERE, creationflags=FLAGS, stdout=open("node.log", "ab"),
                                      stderr=subprocess.STDOUT)
    for _ in range(40):
        if node_up():
            log("node started")
            return True
        time.sleep(0.5)
    log("node did not start - see node.log")
    return False


def reader(proc):
    for line in proc.stdout:
        line = line.strip()
        if not line:
            continue
        log(line)
        try:
            if line.startswith("Threads now "):
                S["threads"] = int(line.split()[2])
            if line.startswith(("Using ", "Fastest: ")):
                S["threads"] = int(line.split()[1])
            if line.startswith("Finding the fastest"):
                S["phase"] = "tuning"
            elif line.startswith("Mining FIZZY"):
                S["phase"] = "mining"
            if "large pages" in line:
                S["speedmode"] = "large pages " + ("on" if "large pages on" in line else "off")
            if line.startswith("height ") and "H/s" in line:
                p = line.split()
                S["work_h"], S["work_diff"], S["hps"] = int(p[1]), int(p[3]), float(p[4])
                if "threads" in p:
                    S["threads"] = int(p[p.index("threads") + 1])
                if "shares" in p:                    # pool mode: shares N ok M bad K stale  share-diff D
                    i = p.index("shares")
                    S["shares_ok"], S["shares_bad"], S["shares_stale"] = int(p[i + 1]), int(p[i + 3]), int(p[i + 5])
                    if "share-diff" in p:
                        S["share_diff"] = int(p[p.index("share-diff") + 1])
                if "fresh work)" in line:
                    S["fresh"] += 1
                S["hist"] = (S["hist"] + [S["hps"]])[-90:]
            elif "block ACCEPTED" in line:          # solo block, or "pool block ACCEPTED" found by this miner
                S["found"] += 1
                S["last_ok"] = time.time()
            elif "block rejected" in line:
                S["rejected"] += 1
        except (ValueError, IndexError):
            pass
    S["phase"] = "idle" if S["miner_proc"] is proc else S["phase"]


def do_start(threads, algo="rx", pool=""):
    S["want"] = (threads, algo, pool)            # what the owner asked for: the HQ watchdog keeps it running
    S["want_t"] = time.time()
    with LOCK:
        if S["miner_proc"] and S["miner_proc"].poll() is None:
            return
        S["phase"] = "starting"
    try:
        if not ensure_node():
            S["phase"] = "idle"
            return
        addr = address()
        threads = max(0, min(int(threads or 0), os.cpu_count() or 2))  # 0 = FIZZY standard: all CPU threads minus 2
        S.update(speedmode="", threads=threads, hps=0.0, hist=[], found=0, rejected=0, since=time.time(), pool=pool or "",
                 shares_ok=0, shares_bad=0, shares_stale=0, share_diff=0, fresh=0)
        cmd = [sys.executable, "-u", "fizzy_miner.py", "--node", NODE_URL, "--address", addr,
               "--threads", str(threads), "--parent", str(os.getpid()), "--slice", "5" if not pool else "20",
               "--algo", "fizzy" if algo == "fizzy" else "rx"]
        if pool:
            cmd += ["--pool", pool]
        p = subprocess.Popen(cmd, cwd=HERE, creationflags=FLAGS, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        S["miner_proc"] = p
        S["phase"] = "preparing"
        S["algo"] = "fizzy" if algo == "fizzy" else "rx"
        log("MINER STARTED%s, %s, %s" % (" on pool " + pool if pool else " solo", "FIZZYHASH" if algo == "fizzy" else "RandomX rx/0", "%d threads" % threads if threads else "auto threads"))
        threading.Thread(target=reader, args=(p,), daemon=True).start()
    except Exception as e:
        S["phase"] = "idle"
        log("start failed: %s" % e)


def do_stop():
    S["want"] = None                             # owner stopped mining: the watchdog leaves it stopped
    p = S["miner_proc"]
    S["miner_proc"] = None
    if p and p.poll() is None:
        p.terminate()
        try:
            p.wait(5)
        except subprocess.TimeoutExpired:
            p.kill()
    S.update(phase="idle", hps=0.0)
    log("MINER STOPPED")


def status():
    mining = bool(S["miner_proc"] and S["miner_proc"].poll() is None)
    if not mining and S["phase"] in ("mining", "tuning", "preparing"):
        S["phase"] = "idle"
    out = dict(phase=S["phase"], mining=mining, algo=S.get("algo", "rx"), threads=S["threads"], speedmode=S["speedmode"],
               cpus=os.cpu_count() or 2, hps=S["hps"], hist=S["hist"], found=S["found"], rejected=S["rejected"],
               uptime=int(time.time() - S["since"]) if mining else 0, work_diff=S["work_diff"],
               log=list(LOG)[-14:], ticker=P.TICKER, reward=P.REWARD / P.COIN, halving=P.HALVING,
               block_time=P.BLOCK_TIME, retarget=P.RETARGET, node=False, pool=S["pool"] if mining else "",
               shares_ok=S["shares_ok"], shares_bad=S["shares_bad"], shares_stale=S["shares_stale"],
               share_diff=S["share_diff"], fresh=S["fresh"])
    try:
        out["address"] = json.load(open("wallet.json"))["address"]
    except Exception:
        out["address"] = ""
    try:
        info = get("/info")
        out.update(node=True, height=info["height"], diff=info["diffs"][out["algo"]], mempool=info["mempool"],
                   peers=len(info["peers"]), tip=info["tip"])
        if out["address"]:
            out["balance"] = get("/balance/" + out["address"])["balance"]
        h = info["height"]
        blocks = get("/blocks?from=%d&count=100" % max(1, h - 7)) if h >= 1 else []
        from fizzy_node import unpack_header
        rows = []
        for b in blocks[-8:]:
            cb = b["txs"][0] if b.get("txs") else {}
            rows.append(dict(h=b.get("height"), hash=b.get("hash", ""), t=unpack_header(bytes.fromhex(b["header"]))["time"],
                             tx=len(b["txs"]) - 1, to=cb.get("to", ""), mine=cb.get("to") == out["address"]))
        out["blocks"] = rows[::-1]
    except Exception as e:
        out["error"] = str(e)
    return out


class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def send(self, data, code=200, ctype="application/json"):
        b = data if isinstance(data, bytes) else json.dumps(data).encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(b)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        try:
            self.wfile.write(b)
        except (ConnectionAbortedError, ConnectionResetError, BrokenPipeError):
            pass                     # the browser closed the page or reloaded: nothing to do

    def host_ok(self):
        return G.local_request(self, DASH_PORT)

    def do_GET(self):
        if not self.host_ok():
            return self.send({"error": "forbidden"}, 403)
        if self.path == "/api/status":
            return self.send(status())
        if self.path == "/api/peers":
            return self.send(netpeers())
        if self.path == "/api/upgrade":
            return self.send(fizzy_notice.shared().get())
        if self.path in ("/", "/index.html"):
            return self.send(open(os.path.join(HERE, "fizzy_minedash.html"), "rb").read(), 200, "text/html; charset=utf-8")
        self.send({"error": "unknown"}, 404)

    def do_POST(self):
        if not G.local_request(self, DASH_PORT, command=True):    # v2.2: web pages and other local ports refused
            return self.send({"error": "forbidden"}, 403)
        try:
            body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0)) or 2))
        except Exception:
            body = {}
        if self.path == "/api/start":
            threading.Thread(target=do_start, args=(body.get("threads", 0), body.get("algo", "rx")), daemon=True).start()
            return self.send({"ok": True})
        if self.path == "/api/stop":
            do_stop()
            return self.send({"ok": True})
        self.send({"error": "unknown"}, 404)


def main():
    try:
        srv = ThreadingHTTPServer(("127.0.0.1", DASH_PORT), H)
    except OSError:
        print("Dashboard already running - opening it.")
        webbrowser.open("http://127.0.0.1:%d/" % DASH_PORT)
        return
    print("FIZZY mining dashboard: http://127.0.0.1:%d/" % DASH_PORT)
    print("Keep this window open. Close it to stop the dashboard, the node and the miner.")
    fizzy_notice.shared().start(fizzy_notice.print_sign)          # 2.2.2: upgrade sign when out of date
    if "--no-browser" not in sys.argv:
        threading.Timer(1.0, lambda: webbrowser.open("http://127.0.0.1:%d/" % DASH_PORT)).start()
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
