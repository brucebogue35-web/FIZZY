"""FIZZY node v4: accounts + signed transfers, mempool, P2P relay/sync, reorg to the heaviest chain.
v12 security: transaction signatures are bound to the FIZZY chain (cannot be replayed on another coin
or test network), request bodies are size-limited, and peers must be plain http(s) URLs.
v13 (launch): built-in developer share of the block subsidy, median-time-past timestamps (stops
difficulty cheating), per-IP rate limiting, fork-point reorgs, seed nodes, fast trusted startup."""
import argparse
import hashlib
import json
import os
import struct
import threading
import time
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import fizzy_ed25519 as ed
import params as P
from fizzyhash import fizzy_hash
import fizzyrx

ALGO_NAMES = {1: "fizzy", 2: "rx"}
ALGO_IDS = {"fizzy": 1, "rx": 2, "fizzyhash": 1, "randomx": 2, "rx/0": 2}


def pow_hash(version, hdr):
    """Proof-of-work hash: version 1 = FIZZYHASH, version 2 = RandomX (rx/0)."""
    return fizzyrx.light_hash(hdr) if version == 2 else fizzy_hash(hdr)


# ---------- primitives ----------
def pack_header(version, prev, merkle, t, diff, nonce):
    return struct.pack("<I32s32sIII", version, prev, merkle, t, diff, nonce)


def unpack_header(h):
    v, prev, merkle, t, diff, nonce = struct.unpack("<I32s32sIII", h)
    return dict(version=v, prev=prev, merkle=merkle, time=t, diff=diff, nonce=nonce)


def target_of(diff):
    return P.MAX_TARGET // max(1, diff)


def reward_at(height):
    return P.REWARD >> (height // P.HALVING)


def canon(o):
    return json.dumps(o, sort_keys=True, separators=(",", ":")).encode()


def txid(tx):
    return hashlib.sha256(canon(tx)).digest()


def merkle_of(txs):
    return hashlib.sha256(b"".join(txid(t) for t in txs)).digest()


def addr_from_pub(pub):
    return P.ADDR_PREFIX + hashlib.sha256(pub).hexdigest()[:40]


def valid_address(a):
    return isinstance(a, str) and a.startswith(P.ADDR_PREFIX) and len(a) == len(P.ADDR_PREFIX) + 40 \
        and all(c in "0123456789abcdef" for c in a[len(P.ADDR_PREFIX):])


def tx_sign_bytes(tx):
    """What a wallet signs. Starts with a FIZZY-only domain tag, so a signature made for FIZZY is invalid
    on any other chain built from this code (and the other way round)."""
    return P.TX_DOMAIN + canon({k: v for k, v in tx.items() if k != "sig"})


TX_KEYS = {"type", "from", "pubkey", "to", "amount", "fee", "nonce", "sig"}


def check_transfer(tx, bal, nonce):
    """Validate tx against state dicts; on success apply it to them and return None, else an error string."""
    try:
        if not isinstance(tx, dict) or set(tx) != TX_KEYS or tx["type"] != "transfer":
            return "bad tx format"
        frm, to, amt, fee, n = tx["from"], tx["to"], tx["amount"], tx["fee"], tx["nonce"]
        if not (valid_address(frm) and valid_address(to)):
            return "bad address"
        for x in (amt, fee, n):
            if not isinstance(x, int) or isinstance(x, bool) or x < 0 or x > 2 ** 62:
                return "bad number"
        if amt < P.MIN_AMOUNT:
            return "amount below minimum 0.005 FZY"
        if fee != P.tx_fee(amt):
            return "fee must be exactly 2%% of the amount (%d units)" % P.tx_fee(amt)
        pub = bytes.fromhex(tx["pubkey"])
        if len(pub) != 32 or addr_from_pub(pub) != frm:
            return "pubkey does not match address"
        if n != nonce.get(frm, 0) + 1:
            return "bad nonce"
        if bal.get(frm, 0) < amt + fee:
            return "insufficient balance"
        if not ed.verify(pub, tx_sign_bytes(tx), bytes.fromhex(tx["sig"])):
            return "bad signature"
    except Exception:
        return "malformed tx"
    bal[frm] -= amt + fee
    bal[to] = bal.get(to, 0) + amt
    nonce[frm] = n
    return None


CB_KEYS = {"type", "to", "amount", "height"}
CB_KEYS_DEV = CB_KEYS | {"dev_to", "dev_amount"}


def make_coinbase(address, h, fees):
    sub = reward_at(h)
    dev = P.dev_share(sub)
    cb = {"type": "coinbase", "to": address, "amount": sub - dev + fees, "height": h}
    if dev:
        cb["dev_to"], cb["dev_amount"] = P.DEV_ADDRESS, dev
    return cb


def check_law():
    """Mainnet nodes refuse to run with anything but the 2% / 2% fee law."""
    if P.NETWORK == "mainnet" and (P.DEV_FEE_BP != P.LAW_DEV_FEE_BP or P.TX_FEE_BP != P.LAW_TX_FEE_BP
                                   or not P.DEV_ADDRESS or P.tx_fee(P.COIN) != 2000000):
        raise SystemExit("FIZZY LAW VIOLATED: mainnet fees must be dev 2%% and tx 2%% (found dev %d bp, tx %d bp)."
                         " This copy has been changed - download FIZZY again." % (P.DEV_FEE_BP, P.TX_FEE_BP))


def make_genesis():
    if P.NETWORK == "testnet":
        msg = P.GENESIS_MSG.encode()
    else:   # the fee law is part of the genesis block: change a fee and you are on a different chain
        msg = ("%s | LAW dev %d bp to %s, tx %d bp | %s" % (P.NETWORK, P.DEV_FEE_BP, P.DEV_ADDRESS,
                                                            P.TX_FEE_BP, P.GENESIS_MSG)).encode()
    merkle = hashlib.sha256(msg).digest()
    hdr = pack_header(1, b"\0" * 32, merkle, P.GENESIS_TIME, P.GENESIS_DIFF, 0)
    return dict(height=0, header=hdr.hex(), hash=fizzy_hash(hdr).hex(), txs=[])


# ---------- chain ----------
class Chain:
    def __init__(self, datadir):
        self.lock = threading.RLock()
        self.mempool = {}
        self._reset()
        self.path = os.path.join(datadir, "chain.jsonl") if datadir else None
        if self.path:
            os.makedirs(datadir, exist_ok=True)
            if os.path.exists(self.path):
                with open(self.path) as f:
                    for line in f:
                        if line.strip():
                            ok, err = self._add(json.loads(line), time.time() + 10 ** 9, persist=False, trusted=True)
                            if not ok:
                                raise SystemExit("corrupt chain file: " + err)

    def _reset(self):
        g = make_genesis()
        self.blocks, self.bal, self.nonce = [g], {}, {}
        self.work = unpack_header(bytes.fromhex(g["header"]))["diff"]
        self.algo_heights = {1: [], 2: []}      # heights of mined blocks per algorithm (genesis not counted)

    @property
    def tip(self):
        return self.blocks[-1]

    def height(self):
        return len(self.blocks) - 1

    def median_time_past(self):
        ts = sorted(unpack_header(bytes.fromhex(b["header"]))["time"] for b in self.blocks[-P.MTP_BLOCKS:])
        return ts[len(ts) // 2]

    def next_diff(self, algo=1):
        """Each algorithm retargets on its own blocks, aiming at BLOCK_TIME between blocks of that algorithm."""
        L = self.algo_heights[algo]
        if not L:
            return P.GENESIS_DIFF_RX if algo == 2 else P.GENESIS_DIFF
        prev = unpack_header(bytes.fromhex(self.blocks[L[-1]]["header"]))
        if len(L) % P.RETARGET != 0:
            return prev["diff"]
        first = unpack_header(bytes.fromhex(self.blocks[L[-P.RETARGET]]["header"]))
        expected = P.BLOCK_TIME * (P.RETARGET - 1)
        span = max(expected // 4, min(expected * 4, prev["time"] - first["time"]))
        return max(1, min(2 ** 32 - 1, prev["diff"] * expected // span))

    # mempool view: which pending transfers can go in the next block
    def _pending_view(self):
        bal, nonce = dict(self.bal), dict(self.nonce)
        remaining = sorted(self.mempool.values(), key=lambda t: (-t["fee"], t["nonce"]))
        chosen, progress = [], True
        while progress and remaining and len(chosen) < P.MAX_TXS:
            progress, nxt = False, []
            for t in remaining:
                if len(chosen) < P.MAX_TXS and check_transfer(t, bal, nonce) is None:
                    chosen.append(t)
                    progress = True
                else:
                    nxt.append(t)
            remaining = nxt
        return chosen, bal, nonce

    def _purge_mempool(self):
        chosen, _, _ = self._pending_view()
        self.mempool = {txid(t).hex(): t for t in chosen}

    def add_tx(self, tx):
        with self.lock:
            tid = txid(tx).hex() if isinstance(tx, dict) else ""
            if tid in self.mempool:
                return False, "known"
            if len(self.mempool) >= P.MAX_MEMPOOL:
                return False, "mempool full"
            _, bal, nonce = self._pending_view()
            err = check_transfer(tx, bal, nonce)
            if err:
                return False, err
            self.mempool[tid] = tx
            return True, tid

    def template(self, address, algo=1):
        with self.lock:
            h = len(self.blocks)
            chosen, _, _ = self._pending_view()
            cb = make_coinbase(address, h, sum(t["fee"] for t in chosen))
            txs = [cb] + chosen
            diff = self.next_diff(algo)
            hdr = pack_header(algo, bytes.fromhex(self.tip["hash"]), merkle_of(txs),
                              max(int(time.time()), self.median_time_past() + 1), diff, 0)
            return dict(height=h, header=hdr.hex(), target=target_of(diff).to_bytes(32, "big").hex(),
                        diff=diff, algo=ALGO_NAMES[algo], txs=txs)

    def _validate(self, blk, now, trusted=False):
        h = len(self.blocks)
        try:
            hdr = bytes.fromhex(blk["header"])
            if len(hdr) != 80:
                return False, "bad header size", None
            H = unpack_header(hdr)
            txs = blk["txs"]
            if blk.get("height", h) != h:
                return False, "stale: wrong height", None
            if H["version"] not in (1, 2):
                return False, "bad version", None
            if H["prev"].hex() != self.tip["hash"]:
                return False, "stale: prev mismatch", None
            if H["time"] <= self.median_time_past() or H["time"] > now + P.MAX_FUTURE:
                return False, "bad time", None
            if H["diff"] != self.next_diff(H["version"]):
                return False, "bad difficulty", None
            if not isinstance(txs, list) or not 1 <= len(txs) <= 1 + P.MAX_TXS:
                return False, "bad tx count", None
            if merkle_of(txs) != H["merkle"]:
                return False, "bad merkle", None
            hh = bytes.fromhex(blk["hash"]) if trusted else pow_hash(H["version"], hdr)
            if len(hh) != 32 or int.from_bytes(hh, "big") > target_of(H["diff"]):
                return False, "insufficient work", None
            bal, nonce, fees = dict(self.bal), dict(self.nonce), 0
            for t in txs[1:]:
                err = check_transfer(t, bal, nonce)
                if err:
                    return False, "bad tx: " + err, None
                fees += t["fee"]
            cb = txs[0]
            if not isinstance(cb, dict) or cb != make_coinbase(cb.get("to"), h, fees) or not valid_address(cb.get("to")):
                return False, "bad coinbase", None
            bal[cb["to"]] = bal.get(cb["to"], 0) + cb["amount"]
            if cb.get("dev_amount"):
                bal[cb["dev_to"]] = bal.get(cb["dev_to"], 0) + cb["dev_amount"]
            blk["hash"], blk["height"] = hh.hex(), h
            return True, "", (bal, nonce, H["diff"], H["version"])
        except Exception as e:
            return False, "malformed: %s" % e, None

    def _add(self, blk, now, persist=True, trusted=False):
        with self.lock:
            ok, err, st = self._validate(blk, now, trusted)
            if not ok:
                return False, err
            clean = dict(height=blk["height"], header=blk["header"], hash=blk["hash"], txs=blk["txs"])
            self.bal, self.nonce = st[0], st[1]
            self.work += st[2]
            self.blocks.append(clean)
            self.algo_heights[st[3]].append(len(self.blocks) - 1)
            if persist and self.path:
                with open(self.path, "a") as f:
                    f.write(json.dumps(clean) + "\n")
            return True, clean["hash"]

    def submit(self, blk):
        with self.lock:
            r = self._add(blk, time.time())
            if r[0]:
                self._purge_mempool()
            return r

    def replace(self, new):
        with self.lock:
            self.blocks, self.bal, self.nonce, self.work = new.blocks, new.bal, new.nonce, new.work
            self.algo_heights = new.algo_heights
            if self.path:
                with open(self.path, "w") as f:
                    for b in self.blocks[1:]:
                        f.write(json.dumps(b) + "\n")
            self._purge_mempool()

    def account(self, address):
        with self.lock:
            chosen, _, _ = self._pending_view()
            n = self.nonce.get(address, 0)
            return dict(address=address, balance=self.bal.get(address, 0) / P.COIN, balance_units=self.bal.get(address, 0),
                        nonce=n, pending_nonce=n + sum(1 for t in chosen if t["from"] == address), ticker=P.TICKER)


# ---------- networking ----------
def http_json(url, data=None, timeout=10):
    req = urllib.request.Request(url, data=json.dumps(data).encode() if data is not None else None,
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read())


def fetch_blocks(peer, start):
    return http_json("%s/blocks?from=%d&count=100" % (peer, start))


def fork_point(chain, peer):
    """Highest height where our block equals the peer's (0 = genesis). Checks back at most 2000 blocks."""
    h = min(chain.height(), http_json(peer + "/info")["height"])
    stop = max(0, h - 2000)
    while h > stop:
        try:
            if http_json("%s/block/%d" % (peer, h))["hash"] == chain.blocks[h]["hash"]:
                return h
        except Exception:
            return None
        h -= 1
    return h if h == 0 else None


def full_replay(chain, peer):
    """Reorg: copy our blocks up to the fork point (already verified, no re-hash), then verify the peer's blocks."""
    fp = fork_point(chain, peer)
    if fp is None:
        return False
    new = Chain(None)
    with chain.lock:
        mine = chain.blocks[1:fp + 1]
    for b in mine:
        if not new._add(dict(b), time.time() + 10 ** 9, persist=False, trusted=True)[0]:
            return False
    start = fp + 1
    while True:
        blks = fetch_blocks(peer, start)
        if not blks:
            break
        for b in blks:
            if not new.submit(b)[0]:
                return False
        start = new.height() + 1
    if new.work > chain.work:
        chain.replace(new)
        return True
    return False


def sync_from(chain, peer):
    info = http_json(peer + "/info")
    if info.get("work", 0) <= chain.work:
        return
    while chain.work < info["work"]:
        blks = fetch_blocks(peer, chain.height() + 1)
        if not blks:
            break
        if not all(chain.submit(b)[0] for b in blks):
            break
    if chain.work < info["work"]:
        full_replay(chain, peer)


class Node:
    def __init__(self, datadir, peers):
        self.chain = Chain(datadir)
        self.peerfile = os.path.join(datadir, "peers.json")
        self.peers = set(peers)
        if os.path.exists(self.peerfile):
            self.peers |= set(json.load(open(self.peerfile)))
        self.wake = threading.Event()

    def add_peer(self, url):
        url = url.strip().rstrip("/")
        if not url.startswith(("http://", "https://")) or len(url) > 200 or any(c in url for c in " \r\n\t") \
                or len(self.peers) >= 32:
            return False
        self.peers.add(url)
        json.dump(sorted(self.peers), open(self.peerfile, "w"))
        self.wake.set()
        return True

    def broadcast(self, path, obj):
        def post(p):
            try:
                http_json(p + path, obj)
            except Exception:
                pass
        for p in list(self.peers):
            threading.Thread(target=post, args=(p,), daemon=True).start()

    def sync_loop(self):
        while True:
            self.wake.wait(P.SYNC_INTERVAL)
            self.wake.clear()
            for p in list(self.peers):
                try:
                    sync_from(self.chain, p)
                except Exception:
                    pass


class RateLimiter:
    def __init__(self, per_sec):
        self.per_sec, self.lock, self.b = per_sec, threading.Lock(), {}

    def ok(self, ip):
        if ip in ("127.0.0.1", "::1"):
            return True
        now = time.time()
        with self.lock:
            tokens, last = self.b.get(ip, (self.per_sec * 2, now))
            tokens = min(self.per_sec * 2, tokens + (now - last) * self.per_sec)
            if len(self.b) > 10000:
                self.b.clear()
            if tokens < 1:
                self.b[ip] = (tokens, now)
                return False
            self.b[ip] = (tokens - 1, now)
            return True


def make_handler(node):
    chain = node.chain
    limiter = RateLimiter(P.RATE_LIMIT)

    class H(BaseHTTPRequestHandler):
        timeout = 20                     # drop connections that stall (slow-client attacks)

        def log_message(self, *a):
            pass

        def handle_one_request(self):
            if not limiter.ok(self.client_address[0]):
                self.close_connection = True
                self.requestline, self.request_version, self.command = "", "HTTP/1.0", "GET"
                try:
                    self.rfile.readline(65537)
                    self.send_response(429)
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                except Exception:
                    pass
                return
            return super().handle_one_request()

        def _send(self, obj, code=200):
            data = json.dumps(obj).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            path, _, qs = self.path.partition("?")
            q = dict(x.split("=", 1) for x in qs.split("&") if "=" in x)
            if path in ("/", "/explorer"):
                try:
                    page = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "explorer.html"), "rb").read()
                except OSError:
                    return self._send(dict(error="explorer.html missing"), 404)
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(page)))
                self.end_headers()
                self.wfile.write(page)
            elif path == "/info":
                t = chain.tip
                self._send(dict(name=P.NAME, ticker=P.TICKER, network=P.NETWORK, dev_fee=P.DEV_FEE_BP / 100,
                                dev_address=P.DEV_ADDRESS, height=t["height"], tip=t["hash"], work=chain.work,
                                diff=unpack_header(bytes.fromhex(t["header"]))["diff"],
                                diffs={"fizzy": chain.next_diff(1), "rx": chain.next_diff(2)},
                                mempool=len(chain.mempool), peers=sorted(node.peers)))
            elif path == "/work":
                if not valid_address(q.get("address", "")):
                    return self._send(dict(error="bad address"), 400)
                algo = ALGO_IDS.get(q.get("algo", "fizzy").lower())
                if not algo:
                    return self._send(dict(error="unknown algo, use fizzy or rx"), 400)
                self._send(chain.template(q["address"], algo))
            elif path == "/blocks":
                try:
                    s, c = int(q.get("from", 1)), min(100, int(q.get("count", 100)))
                    self._send(chain.blocks[max(s, 1):max(s, 1) + c])
                except ValueError:
                    self._send(dict(error="bad range"), 400)
            elif path.startswith("/block/"):
                try:
                    self._send(chain.blocks[int(path[7:])])
                except (ValueError, IndexError):
                    self._send(dict(error="not found"), 404)
            elif path.startswith("/balance/"):
                self._send(chain.account(path[9:]))
            elif path == "/mempool":
                self._send(list(chain.mempool.values()))
            elif path == "/peers":
                self._send(dict(peers=sorted(node.peers)))
            else:
                self._send(dict(error="unknown"), 404)

        def do_POST(self):
            try:
                n = int(self.headers.get("Content-Length", 0))
                if n < 0 or n > P.MAX_BODY:
                    return self._send(dict(error="request too large"), 413)
                body = json.loads(self.rfile.read(n))
            except Exception:
                return self._send(dict(error="bad json"), 400)
            if self.path == "/submit":
                ok, msg = chain.submit(body)
                if ok:
                    node.broadcast("/submit", body)
                elif msg.startswith("stale"):
                    node.wake.set()      # someone is ahead of us, go sync
                self._send(dict(ok=ok, msg=msg), 200 if ok else 400)
            elif self.path == "/tx":
                ok, msg = chain.add_tx(body)
                if ok:
                    node.broadcast("/tx", body)
                self._send(dict(ok=ok, msg=msg), 200 if ok else 400)
            elif self.path == "/addpeer":
                if self.client_address[0] not in ("127.0.0.1", "::1"):
                    return self._send(dict(error="local only"), 403)
                ok = node.add_peer(str(body.get("peer", "")))
                self._send(dict(ok=ok), 200 if ok else 400)
            else:
                self._send(dict(error="unknown"), 404)
    return H


def main():
    ap = argparse.ArgumentParser(description="FIZZY node")
    ap.add_argument("--datadir", default="fizzy_data")
    ap.add_argument("--port", type=int, default=P.RPC_PORT)
    ap.add_argument("--host", default="127.0.0.1", help="use 0.0.0.0 to accept miners and peers from other machines")
    ap.add_argument("--parent", type=int, default=0, help=argparse.SUPPRESS)
    ap.add_argument("--peers", nargs="*", default=[], help="peer node URLs, e.g. http://192.168.1.20:8645")
    ap.add_argument("--no-seeds", action="store_true", help="do not connect to the built-in seed nodes")
    a = ap.parse_args()
    if not a.no_seeds:
        a.peers = list(a.peers) + [s for s in P.SEEDS if s.rstrip("/") not in
                                   ("http://127.0.0.1:%d" % a.port, "http://localhost:%d" % a.port)]
    if a.parent:
        import fizzy_cpu
        fizzy_cpu.watch_parent(a.parent)
    check_law()
    os.makedirs(a.datadir, exist_ok=True)
    if a.host != "127.0.0.1" and os.name == "nt":
        try:                                   # public node: keep Windows awake while it runs
            import ctypes
            ctypes.windll.kernel32.SetThreadExecutionState(0x80000001)
        except Exception:
            pass
    node = Node(a.datadir, a.peers)
    threading.Thread(target=node.sync_loop, daemon=True).start()
    print("FIZZY %s node: height %d, %d peers, listening on %s:%d" % (P.NETWORK, node.chain.height(), len(node.peers), a.host, a.port))
    if P.DEV_ADDRESS:
        print("Developer share: %.2f%% of each block subsidy to %s" % (P.DEV_FEE_BP / 100, P.DEV_ADDRESS))
    ThreadingHTTPServer((a.host, a.port), make_handler(node)).serve_forever()


if __name__ == "__main__":
    main()
