"""FIZZY mining pool (v2.1). Miners anywhere point FIZZY miners at it and are paid by share (PPLNS).

How it works
- The pool asks its own FIZZY node for block templates. Blocks pay the pool wallet (2% dev share stays law).
- Each miner gets its own job (unique header time), so no two miners search the same hashes.
- Miners send "shares": hashes that beat an easier target. Every share is checked here with the real
  proof-of-work hash. Share difficulty adjusts per miner (aim: one share every ~15 seconds).
- When a share also beats the block target, the pool sends the block to its node at once.
- PPLNS: a found block pays everyone who sent the last 2 x block-difficulty worth of shares, by share weight.
- Credits become payable after CONFIRM blocks on top (orphaned blocks pay nothing). Balances of at least
  the payout minimum are paid automatically from the pool wallet. The network's 2% transaction fee comes
  out of each payout (the miner receives the amount; amount + 2% equals what is taken from the balance).
- Syncing: the pool watches its node every second; a new block makes all old jobs stale at once and the
  pool's /pool/tip lets miners drop stale work within a second.

Run: POOL.bat  (or python fizzy_pool.py --host 0.0.0.0).  Miners: MINE.bat with a pool URL, or FIZZY HQ (Pool).
Pool page: http://<pool-ip>:8655/

v2.2 security: a computer that keeps sending fake shares is blocked for 15 minutes (each share costs the pool a
real hash to check), the wallet unlock only works from FIZZY HQ on this PC (web pages are refused) and locks for
5 minutes after 5 wrong passwords, and the duplicate-share memory is capped."""
import argparse
import collections
import getpass
import json
import os
import random
import struct
import sys
import threading
import time
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import params as P
import fizzy_guard as G
import fizzy_node as N
import fizzy_wallet as W
from fizzy_version import VERSION
import fizzy_notice

POOL_PORT = 8655
SHARE_SECONDS = 15            # vardiff aim: one share per miner every ~15 s
START_DIFF = {"fizzy": 2000, "rx": 2000}
MIN_DIFF = 50
PPLNS_FACTOR = 2              # window = 2 x block difficulty of shares
CONFIRM = 10                  # blocks on top before a pool block's credits can be paid
STALE_GRACE = 2.0             # seconds after a new block during which shares for the old block still count (not as blocks)
SLOTS = 240                   # distinct header times handed out per template (each 1 s apart, all < MAX_FUTURE)
TEMPLATE_REFRESH = 15         # seconds: refresh templates so new transactions get into pool blocks
HASHRATE_WINDOW = 600
BAD_SHARES = 30               # fake shares from one IP address within BAD_WINDOW seconds -> blocked
BAD_WINDOW = 300
BLOCK_SECONDS = 900           # how long a share flooder is blocked
UNLOCK_TRIES = 5              # wrong wallet passwords before the unlock is locked
UNLOCK_LOCK = 300             # seconds


def http(url, data=None, timeout=10):
    req = urllib.request.Request(url, data=json.dumps(data).encode() if data is not None else None,
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read())
    except urllib.error.HTTPError as e:
        return json.loads(e.read())


def fmt(units):
    return W.fmt(int(units))


class Pool:
    def __init__(self, node_url, wallet_path, datadir, fee_pct=0.0, payout_min=1.0, password=None):
        self.node = node_url.rstrip("/")
        self.lock = threading.RLock()
        self.datadir = datadir
        os.makedirs(datadir, exist_ok=True)
        self.state_path = os.path.join(datadir, "pool_state.json")
        self.wallet_path = wallet_path
        w = json.load(open(wallet_path))
        self.address = w["address"]
        self.wallet = None
        self.payout_note = ""
        # Never ask for a password here: started hidden by FIZZY HQ there is no window to type it in (Windows would
        # wait forever). An encrypted wallet without a password just means payouts wait until unlocked in HQ.
        try:
            if not W.is_encrypted(wallet_path):
                self.wallet = W.load_wallet(wallet_path)
            elif password:
                self.wallet = W.load_wallet(wallet_path, password)
            else:
                self.payout_note = "payouts paused: unlock them in FIZZY HQ (Pool panel) with the wallet password"
        except Exception as e:
            self.payout_note = "payouts paused: %s - unlock them in FIZZY HQ (Pool panel)" % str(e)[:60]
        self.fee_bp = int(round(fee_pct * 100))
        self.payout_min = int(payout_min * P.COIN)
        # live state
        self.tip = dict(height=-1, hash="")
        self.tip_changed = 0.0
        self.templates = {}           # algo -> dict(height, seq, header(bytes), txs, block_target(int), diff, made, base_time)
        self.tseq = 0
        self.slot = random.randrange(SLOTS)
        self.jobs = {}                # job_id -> dict(algo, height, seq, header(bytes), share_diff, addr, worker, made)
        self.jctr = 0
        self.seen = set()             # (height, header-with-nonce) already credited
        self.workers = {}             # (addr, worker) -> dict(diff{algo}, last, shares, samples deque[(t, weight, algo)])
        # persistent
        self.shares = collections.deque()          # (time, addr, weight, algo)
        self.balances = {}            # addr -> confirmed units owed
        self.paid = {}                # addr -> units paid out in total
        self.blocks = []              # found blocks
        self.payments = []            # payouts
        self.stats = dict(shares=0, stale=0, invalid=0, dup=0, blocks=0, orphaned=0, blocked=0)
        self.bad = {}                 # ip -> [window start, fake shares]
        self.blocked = {}             # ip -> time the block ends
        self.unlock_fails, self.unlock_until = 0, 0.0
        self._load()
        self.dirty = False

    # ---------- persistence
    def _load(self):
        try:
            st = json.load(open(self.state_path))
        except Exception:
            return
        self.balances = {k: int(v) for k, v in st.get("balances", {}).items()}
        self.paid = {k: int(v) for k, v in st.get("paid", {}).items()}
        self.blocks = st.get("blocks", [])[-500:]
        self.payments = st.get("payments", [])[-1000:]
        self.shares = collections.deque(tuple(x) for x in st.get("shares", []))
        self.stats.update(st.get("stats", {}))

    def unlock(self, password):
        """Open the pool wallet so payouts can run (password stays in memory only)."""
        if time.time() < self.unlock_until:
            return False, "too many wrong passwords - try again in %d s" % (self.unlock_until - time.time())
        if W.is_encrypted(self.wallet_path) and not password:
            return False, "type the wallet password"
        try:
            w = W.load_wallet(self.wallet_path, password) if W.is_encrypted(self.wallet_path) \
                else W.load_wallet(self.wallet_path)
        except Exception as e:
            self.unlock_fails += 1
            if self.unlock_fails >= UNLOCK_TRIES:
                self.unlock_fails, self.unlock_until = 0, time.time() + UNLOCK_LOCK
                print("%s pool unlock locked for %d s after %d wrong passwords" % (
                    time.strftime("%H:%M:%S"), UNLOCK_LOCK, UNLOCK_TRIES), flush=True)
            return False, str(e)[:80]
        self.unlock_fails = 0
        self.wallet, self.payout_note = w, ""
        print("%s payouts unlocked" % time.strftime("%H:%M:%S"), flush=True)
        return True, "payouts on"

    def save(self):
        with self.lock:
            st = dict(version=VERSION, address=self.address, balances=self.balances, paid=self.paid,
                      blocks=self.blocks[-500:], payments=self.payments[-1000:], shares=list(self.shares),
                      stats=self.stats)
            data = json.dumps(st)
            self.dirty = False
        tmp = self.state_path + ".tmp"
        try:
            with open(tmp, "w") as f:
                f.write(data)
            os.replace(tmp, self.state_path)
        except OSError:
            self.dirty = True              # file busy (OneDrive, antivirus): the pool loop tries again in 5 seconds
            print("pool state not saved yet - trying again", flush=True)

    # ---------- chain watching (pool syncing)
    def refresh_tip(self):
        try:
            t = http(self.node + "/tip", timeout=3)
            if "height" not in t:
                i = http(self.node + "/info", timeout=3)
                t = dict(height=i["height"], hash=i["tip"])
        except Exception:
            return False
        with self.lock:
            if t["hash"] != self.tip["hash"]:
                self.tip = dict(height=t["height"], hash=t["hash"])
                self.tip_changed = time.time()
                self.templates.clear()            # every old job is now stale
                self.seen = {s for s in self.seen if s[0] > t["height"]}
                return True
        return False

    def template(self, algo):
        with self.lock:
            t = self.templates.get(algo)
            if t and t["height"] == self.tip["height"] + 1 and time.time() - t["made"] < TEMPLATE_REFRESH:
                return t
        w = http("%s/work?address=%s&algo=%s&v=%s&pool=1" % (self.node, self.address, algo, VERSION), timeout=10)
        if "error" in w:
            raise RuntimeError(w["error"])
        hdr = bytes.fromhex(w["header"])
        with self.lock:
            self.tseq += 1
            t = dict(height=w["height"], seq=self.tseq, header=hdr, txs=w["txs"], diff=w["diff"],
                     block_target=N.target_of(w["diff"]), made=time.time(), base_time=struct.unpack_from("<I", hdr, 68)[0])
            self.templates[algo] = t
            return t

    # ---------- miners
    def _worker(self, addr, worker):
        k = (addr, worker)
        w = self.workers.get(k)
        if w is None:
            now = time.time()
            w = self.workers[k] = dict(diff=dict(START_DIFF), last=now, shares=0, samples=collections.deque(),
                                       first=now, vd={"fizzy": [now, 0, 0], "rx": [now, 0, 0]})   # vardiff: since, weight, n
        return w

    def _vardiff(self, wk, algo, weight, block_diff):
        """Share difficulty per computer and algorithm, aiming for one share every SHARE_SECONDS.
        Retargets from the MEASURED hashrate (total share weight / time) every 6 shares or 60 s, never more than
        x4 or /4 at once, and never above the block difficulty. v2.1.1: before this, every quick share doubled it
        and a burst of shares sent it to 68 trillion, so no share could ever be found."""
        now = time.time()
        v = wk["vd"][algo]
        if weight:
            v[1] += weight
            v[2] += 1
        el = now - v[0]
        if v[2] >= 6 or el >= 60:
            d = wk["diff"][algo]
            if v[2]:
                want = v[1] / max(el, 1.0) * SHARE_SECONDS
            else:
                want = d / 4                                   # no shares for a minute: make it easier
            nd = int(max(d / 4, min(d * 4, want)))
            wk["diff"][algo] = max(MIN_DIFF, min(nd, max(MIN_DIFF, block_diff)))
            wk["vd"][algo] = [now, 0, 0]

    def get_work(self, addr, worker, algo, ver="", ip=""):
        if not N.valid_address(addr):
            return dict(error="bad address")
        if algo not in ("fizzy", "rx"):
            return dict(error="unknown algo, use fizzy or rx")
        worker = (str(worker) or "default")[:32]
        t = self.template(algo)
        ver = str(ver or "")[:12]
        ver = ver if fizzy_notice.vtuple(ver) != (0,) else ""
        with self.lock:
            wk = self._worker(addr, worker)
            wk["ip"] = str(ip)[:45]
            wk["ver"] = ver                                   # "" = a miner older than 2.2.2 (it does not say)
            if not ver and P.NETWORK == "mainnet" and time.time() - wk.get("nudged", 0) > fizzy_notice.CHECK_EVERY:
                # 2.2.2 upgrade sign for OLD miners: they print "pool error: <text>" in their window, wait 5 seconds
                # and carry on mining. Once every 10 minutes, so it costs them under 1% of mining time.
                wk["nudged"] = time.time()
                latest = fizzy_notice.shared().get()["latest"]
                return dict(error="*** %s *** your miner is an older version - download v%s from %s" % (
                    fizzy_notice.message(latest), latest, fizzy_notice.DOWNLOAD))
            self._vardiff(wk, algo, 0, t["diff"])            # lowers a difficulty that has gone a minute without shares
            self.slot = (self.slot + 1) % SLOTS
            hdr = bytearray(t["header"])
            # unique time per job, but never more than 10 minutes ahead of the clock (nodes allow 15)
            tt = min(t["base_time"] + self.slot, max(t["base_time"], int(time.time()) + 600))
            struct.pack_into("<I", hdr, 68, tt)
            diff = min(max(MIN_DIFF, wk["diff"][algo]), t["diff"])   # a share is never harder than a block
            self.jctr += 1
            jid = "%x" % self.jctr
            self.jobs[jid] = dict(algo=algo, height=t["height"], seq=t["seq"], header=bytes(hdr), txs=t["txs"],
                                  share_diff=diff, block_target=t["block_target"], block_diff=t["diff"], addr=addr, worker=worker,
                                  made=time.time())
            if len(self.jobs) > 50000:
                for k in sorted(self.jobs, key=lambda j: self.jobs[j]["made"])[:10000]:
                    del self.jobs[k]
            return dict(job_id=jid, height=t["height"], header=bytes(hdr).hex(), algo=algo, diff=t["diff"],
                        share_diff=diff, target=N.target_of(diff).to_bytes(32, "big").hex(),
                        block_target=t["block_target"].to_bytes(32, "big").hex(), tip=self.tip["hash"])

    def is_blocked(self, ip):
        with self.lock:
            until = self.blocked.get(ip)
            if until and until < time.time():
                del self.blocked[ip]
                return False
            return bool(until)

    def _fake_share(self, ip):
        """Count a share that cost a real hash to check but was worthless; block the IP if it keeps happening."""
        if not ip or ip in G.LOCAL_IPS:
            return
        now = time.time()
        with self.lock:
            b = self.bad.get(ip)
            if not b or now - b[0] > BAD_WINDOW:
                b = self.bad[ip] = [now, 0]
            b[1] += 1
            if b[1] >= BAD_SHARES:
                self.blocked[ip] = now + BLOCK_SECONDS
                self.stats["blocked"] += 1
                del self.bad[ip]
                print("%s blocked %s for %d min: %d fake shares" % (time.strftime("%H:%M:%S"), ip,
                                                                   BLOCK_SECONDS // 60, BAD_SHARES), flush=True)
            if len(self.bad) > 10000:
                self.bad.clear()

    def submit(self, body, ip=""):
        try:
            jid, nonce = str(body["job_id"]), int(body["nonce"])
        except Exception:
            return dict(ok=False, msg="bad share")
        with self.lock:
            job = self.jobs.get(jid)
        if not job or not 0 <= nonce < 2 ** 32:
            with self.lock:
                self.stats["invalid"] += 1
            return dict(ok=False, msg="unknown job")
        hdr = bytearray(job["header"])
        struct.pack_into("<I", hdr, 76, nonce)
        hdr = bytes(hdr)
        key = (job["height"], hdr)
        with self.lock:
            current = job["height"] == self.tip["height"] + 1
            late = not current and job["height"] == self.tip["height"] and time.time() - self.tip_changed < STALE_GRACE
            if not current and not late:
                self.stats["stale"] += 1
                return dict(ok=False, msg="stale (new block)", stale=True)
            if key in self.seen:
                self.stats["dup"] += 1
                return dict(ok=False, msg="duplicate share")
            if len(self.seen) > 500000:
                self.seen.clear()
            self.seen.add(key)
        hh = N.pow_hash(N.ALGO_IDS[job["algo"]], hdr)       # real proof-of-work check, done here
        v = int.from_bytes(hh, "big")
        if v > N.target_of(job["share_diff"]):
            with self.lock:
                self.stats["invalid"] += 1
            self._fake_share(ip)
            return dict(ok=False, msg="share above target")
        now = time.time()
        block = None
        if current and v <= job["block_target"]:
            block = self._found_block(job, hdr, hh)
        with self.lock:
            self.shares.append((round(now, 1), job["addr"], job["share_diff"], job["algo"]))
            self._trim_shares()
            self.stats["shares"] += 1
            wk = self._worker(job["addr"], job["worker"])
            wk["shares"] += 1
            wk["samples"].append((now, job["share_diff"], job["algo"]))
            while wk["samples"] and wk["samples"][0][0] < now - HASHRATE_WINDOW:
                wk["samples"].popleft()
            wk["last"] = now
            self._vardiff(wk, job["algo"], job["share_diff"], job.get("block_diff", job["share_diff"]))
            self.dirty = True
        return dict(ok=True, msg="block found!" if block and block.get("accepted") else "share accepted",
                    block=bool(block and block.get("accepted")), next_diff=wk["diff"][job["algo"]])

    def _trim_shares(self):
        # keep enough for PPLNS on both algorithms (largest block diff x factor), capped in length
        need = PPLNS_FACTOR * max([t["diff"] for t in self.templates.values()] + [1]) * 2
        total = 0
        keep = 0
        for s in reversed(self.shares):
            total += s[2]
            keep += 1
            if total >= need and keep > 200:
                break
        while len(self.shares) > keep or len(self.shares) > 200000:
            self.shares.popleft()

    def _credits(self, algo, block_diff, amount):
        """PPLNS: last PPLNS_FACTOR x block difficulty of shares (same algorithm), by weight."""
        window = PPLNS_FACTOR * block_diff
        w, got = {}, 0
        for (_, addr, weight, a) in reversed(self.shares):
            if a != algo:
                continue
            take = min(weight, window - got)
            w[addr] = w.get(addr, 0) + take
            got += take
            if got >= window:
                break
        if not got:
            return {}
        net = amount - amount * self.fee_bp // 10000
        cr = {a: net * x // got for a, x in w.items()}
        return cr

    def _found_block(self, job, hdr, hh):
        r = http(self.node + "/submit", dict(height=job["height"], header=hdr.hex(), txs=job["txs"]), timeout=15)
        ok = bool(r.get("ok"))
        cb = job["txs"][0]
        rec = dict(height=job["height"], hash=hh.hex(), time=int(time.time()), algo=job["algo"], finder=job["addr"],
                   worker=job["worker"], reward=cb["amount"], status="pending" if ok else "rejected",
                   msg=r.get("msg", ""), accepted=ok)
        with self.lock:
            if ok:
                diff = struct.unpack_from("<I", hdr, 72)[0]
                # include the winning share itself
                self.shares.append((round(time.time(), 1), job["addr"], job["share_diff"], job["algo"]))
                rec["credits"] = self._credits(job["algo"], diff, cb["amount"])
                self.shares.pop()
                self.stats["blocks"] += 1
            self.blocks.append(rec)
            self.dirty = True
        print("%s BLOCK %d by %s (%s): %s" % (time.strftime("%H:%M:%S"), job["height"], job["addr"][:14], job["worker"],
                                            "ACCEPTED" if ok else "rejected " + r.get("msg", "")), flush=True)
        if ok:
            threading.Thread(target=self.refresh_tip, daemon=True).start()
        return rec

    def confirm_blocks(self):
        with self.lock:
            pend = [b for b in self.blocks if b["status"] == "pending"]
            h = self.tip["height"]
        for b in pend:
            if h - b["height"] < CONFIRM:
                continue
            try:
                onchain = http("%s/block/%d" % (self.node, b["height"]), timeout=5).get("hash")
            except Exception:
                continue
            with self.lock:
                if onchain == b["hash"]:
                    b["status"] = "confirmed"
                    for a, u in b.get("credits", {}).items():
                        if a == self.address:          # the pool owner's own share is already in the pool wallet
                            self.paid[a] = self.paid.get(a, 0) + int(u)
                        else:
                            self.balances[a] = self.balances.get(a, 0) + int(u)
                else:
                    b["status"] = "orphaned"
                    self.stats["orphaned"] += 1
                self.dirty = True

    def payouts(self):
        if not self.wallet:
            return
        with self.lock:
            due = sorted(((u, a) for a, u in self.balances.items() if u >= self.payout_min and a != self.address),
                         reverse=True)[:50]
        if not due:
            return
        try:
            acct = http(self.node + "/balance/" + self.address, timeout=5)
        except Exception:
            return
        spend, nonce = acct["balance_units"], acct["pending_nonce"]
        for owed, addr in due:
            amt = owed * 10000 // (10000 + P.TX_FEE_BP)
            while amt > 0 and amt + P.tx_fee(amt) > owed:
                amt -= 1
            if amt < P.MIN_AMOUNT:
                continue
            fee = P.tx_fee(amt)
            if amt + fee > spend:
                self.payout_note = "payouts waiting: pool wallet has %s FZY spendable, needs %s" % (fmt(spend), fmt(amt + fee))
                break
            tx = W.make_tx(self.wallet, addr, amt, fee, nonce + 1)
            r = http(self.node + "/tx", tx, timeout=10)
            if not r.get("ok"):
                self.payout_note = "payout to %s failed: %s" % (addr[:14], r.get("msg"))
                break
            nonce += 1
            spend -= amt + fee
            with self.lock:
                self.balances[addr] = self.balances.get(addr, 0) - amt - fee
                if self.balances[addr] <= 0:
                    del self.balances[addr]
                self.paid[addr] = self.paid.get(addr, 0) + amt
                self.payments.append(dict(time=int(time.time()), to=addr, amount=amt, fee=fee, txid=r.get("msg", "")))
                self.dirty = True
            self.save()            # record it now: a restart in the next seconds must never pay the same miner twice
            self.payout_note = ""
            print("%s PAID %s FZY to %s (fee %s)" % (time.strftime("%H:%M:%S"), fmt(amt), addr[:14], fmt(fee)), flush=True)

    # ---------- stats
    def _rates(self, samples, since=0):
        """Hashes per second from share weights over the last 10 minutes (or since the miner connected)."""
        now = time.time()
        span = max(30.0, min(HASHRATE_WINDOW, now - since)) if since else HASHRATE_WINDOW
        r = {"fizzy": 0.0, "rx": 0.0}
        for t, w, a in samples:
            if t >= now - span:
                r[a] += w
        return {a: v / span for a, v in r.items()}

    def pool_stats(self):
        with self.lock:
            now = time.time()
            active = {k: v for k, v in self.workers.items() if now - v["last"] < HASHRATE_WINDOW}
            tot = {"fizzy": 0.0, "rx": 0.0}
            for v in active.values():
                for a, x in self._rates(v["samples"], v["first"]).items():
                    tot[a] += x
            pending = {}
            for b in self.blocks:
                if b["status"] == "pending":
                    for a, u in b.get("credits", {}).items():
                        pending[a] = pending.get(a, 0) + u
            return dict(name="FIZZY pool", version=VERSION, network=P.NETWORK, ticker=P.TICKER,
                        height=self.tip["height"], tip=self.tip["hash"], address=self.address,
                        hashrate=tot, miners=len({k[0] for k in active}), workers=len(active),
                        fee=self.fee_bp / 100, payout_min=self.payout_min / P.COIN, confirmations=CONFIRM,
                        pplns=PPLNS_FACTOR, tx_fee=P.TX_FEE_BP / 100, dev_fee=P.DEV_FEE_BP / 100,
                        payouts=bool(self.wallet), payout_note=self.payout_note,
                        diffs={a: t["diff"] for a, t in self.templates.items()},
                        stats=dict(self.stats), owed=sum(self.balances.values()) / P.COIN,
                        pending=sum(pending.values()) / P.COIN, paid=sum(self.paid.values()) / P.COIN,
                        blocks=[{k: v for k, v in b.items() if k != "credits"} for b in self.blocks[-15:][::-1]],
                        payments=self.payments[-15:][::-1], upgrade=fizzy_notice.shared().get())

    def miner_stats(self, addr):
        with self.lock:
            now = time.time()
            ws = {k[1]: v for k, v in self.workers.items() if k[0] == addr}
            rate = {"fizzy": 0.0, "rx": 0.0}
            workers = []
            latest = fizzy_notice.shared().get()["latest"]
            for name, v in ws.items():
                r = self._rates(v["samples"], v["first"])
                for a in rate:
                    rate[a] += r[a]
                workers.append(dict(name=name, hashrate=r, shares=v["shares"], last=round(now - v["last"], 1),
                                    diff=v["diff"], online=now - v["last"] < 120,
                                    version=v.get("ver") or "older",
                                    outdated=fizzy_notice.is_older(v.get("ver") or "0", latest)))
            pending = sum(b.get("credits", {}).get(addr, 0) for b in self.blocks if b["status"] == "pending")
            window = sum(s[2] for s in self.shares if s[1] == addr)
            allw = sum(s[2] for s in self.shares) or 1
            old = [w["name"] for w in workers if w["online"] and w["outdated"]]
            upgrade = dict(outdated=bool(old), latest=latest, download=fizzy_notice.DOWNLOAD,
                           message=fizzy_notice.message(latest) if old else "",
                           detail=("Your mining computer%s %s %s an older FIZZYCOIN. Download v%s from %s and run it." % (
                               "s" if len(old) > 1 else "", ", ".join(old), "run" if len(old) > 1 else "runs", latest,
                               fizzy_notice.DOWNLOAD)) if old else "")
            return dict(address=addr, hashrate=rate, workers=workers, upgrade=upgrade, owed=self.balances.get(addr, 0) / P.COIN,
                        pending=pending / P.COIN, paid=self.paid.get(addr, 0) / P.COIN, share_pct=100.0 * window / allw,
                        payout_min=self.payout_min / P.COIN,
                        payments=[p for p in self.payments if p["to"] == addr][-10:][::-1],
                        blocks=[b["height"] for b in self.blocks if b.get("finder") == addr][-10:][::-1])

    def admin_stats(self):
        """Everything the pool owner needs on one page (FIZZY HQ on this PC only): every miner, payments, blocks,
        blocked computers. Not shown to the public."""
        with self.lock:
            now = time.time()
            miners = {}
            for (addr, name), v in self.workers.items():
                m = miners.setdefault(addr, dict(address=addr, workers=0, online=0, hashrate={"fizzy": 0.0, "rx": 0.0},
                                                 shares=0, last=None))
                r = self._rates(v["samples"], v["first"])
                for a in r:
                    m["hashrate"][a] += r[a]
                m["workers"] += 1
                m["online"] += 1 if now - v["last"] < 120 else 0
                m["shares"] += v["shares"]
                age = round(now - v["last"], 1)
                m["last"] = age if m["last"] is None else min(m["last"], age)
            for addr in set(self.balances) | set(self.paid):
                miners.setdefault(addr, dict(address=addr, workers=0, online=0, hashrate={"fizzy": 0.0, "rx": 0.0},
                                             shares=0, last=None))
            allw = sum(s[2] for s in self.shares) or 1
            win = {}
            for s in self.shares:
                win[s[1]] = win.get(s[1], 0) + s[2]
            pend = {}
            for b in self.blocks:
                if b["status"] == "pending":
                    for a, u in b.get("credits", {}).items():
                        pend[a] = pend.get(a, 0) + u
            for a, m in miners.items():
                m.update(owed=self.balances.get(a, 0) / P.COIN, paid=self.paid.get(a, 0) / P.COIN,
                         pending=pend.get(a, 0) / P.COIN, share_pct=100.0 * win.get(a, 0) / allw,
                         blocks=sum(1 for b in self.blocks if b.get("finder") == a))
            rows = sorted(miners.values(), key=lambda m: (-(m["hashrate"]["rx"] + m["hashrate"]["fizzy"]), -m["owed"]))
            latest = fizzy_notice.shared().get()["latest"]
            computers = []                                 # 2.2.2: every mining computer with its FIZZY version
            for (addr, name), v in self.workers.items():
                ver = v.get("ver") or ""
                computers.append(dict(address=addr, name=name, ip=v.get("ip", ""), version=ver or "older",
                                      outdated=fizzy_notice.is_older(ver or "0", latest),
                                      online=now - v["last"] < 120, last=round(now - v["last"], 1),
                                      hashrate=self._rates(v["samples"], v["first"]), shares=v["shares"]))
            computers.sort(key=lambda c: (not c["online"], c["last"]))
            return dict(miners=rows[:300], computers=computers[:500], latest=latest, payments=self.payments[-40:][::-1],
                        blocks=[{k: v for k, v in b.items() if k != "credits"} for b in self.blocks[-40:][::-1]],
                        blocked=[dict(ip=ip, left=round(t - now)) for ip, t in self.blocked.items() if t > now],
                        unlock_locked=max(0, round(self.unlock_until - now)), payout_note=self.payout_note,
                        payouts=bool(self.wallet), address=self.address, stats=dict(self.stats))

    # ---------- loops
    def loop(self):
        last_save = last_pay = last_conf = 0
        while True:
            try:
                self.refresh_tip()
                now = time.time()
                if now - last_conf > 10:
                    last_conf = now
                    self.confirm_blocks()
                if now - last_pay > 60:
                    last_pay = now
                    self.payouts()
                if self.dirty and now - last_save > 5:
                    last_save = now
                    self.save()
            except Exception as e:
                print("pool loop problem:", e, flush=True)
            time.sleep(1)


def make_handler(pool):
    limiter = N.RateLimiter(40)

    class H(BaseHTTPRequestHandler):
        timeout = 20

        def log_message(self, *a):
            pass

        def _send(self, obj, code=200, ctype="application/json"):
            data = obj if isinstance(obj, bytes) else json.dumps(obj).encode()
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Access-Control-Allow-Origin", "*")
            self.send_header("Content-Length", str(len(data)))
            try:
                self.end_headers()
                self.wfile.write(data)
            except (ConnectionAbortedError, ConnectionResetError, BrokenPipeError):
                pass                                       # the other side gave up waiting: nothing to do

        def do_GET(self):
            if not limiter.ok(self.client_address[0]) or pool.is_blocked(self.client_address[0]):
                return self._send(dict(error="slow down"), 429)
            path, _, qs = self.path.partition("?")
            q = dict(x.split("=", 1) for x in qs.split("&") if "=" in x)
            try:
                if path in ("/", "/pool"):
                    return self._send(open(os.path.join(HERE, "fizzy_pool.html"), "rb").read(), 200, "text/html; charset=utf-8")
                if path == "/pool/tip":
                    return self._send(dict(height=pool.tip["height"], hash=pool.tip["hash"]))
                if path == "/pool/work":
                    return self._send(pool.get_work(q.get("address", ""), q.get("worker", "default"),
                                                    q.get("algo", "rx").lower(), q.get("v", ""),
                                                    self.client_address[0]))
                if path == "/upgrade":
                    return self._send(fizzy_notice.shared().get())
                if path == "/pool/stats":
                    return self._send(pool.pool_stats())
                if path == "/pool/admin":                          # FIZZY HQ on this PC only
                    if not G.local_request(self, self.server.server_address[1]):
                        return self._send(dict(error="local only"), 403)
                    return self._send(pool.admin_stats())
                if path.startswith("/pool/miner/"):
                    a = path[12:]
                    if not N.valid_address(a):
                        return self._send(dict(error="bad address"), 400)
                    return self._send(pool.miner_stats(a))
            except Exception as e:
                return self._send(dict(error=str(e)[:200]), 503)
            self._send(dict(error="unknown"), 404)

        def do_POST(self):
            if not limiter.ok(self.client_address[0]) or pool.is_blocked(self.client_address[0]):
                return self._send(dict(error="slow down"), 429)
            try:
                n = int(self.headers.get("Content-Length", 0))
                if not 0 < n < 4096:
                    return self._send(dict(error="bad size"), 413)
                body = json.loads(self.rfile.read(n))
            except Exception:
                return self._send(dict(error="bad json"), 400)
            if self.path == "/pool/submit" and isinstance(body, dict):
                return self._send(pool.submit(body, self.client_address[0]))
            if self.path == "/pool/unlock" and isinstance(body, dict):      # FIZZY HQ on this PC only
                if not G.local_request(self, self.server.server_address[1], command=True):
                    return self._send(dict(error="local only"), 403)
                ok, msg = pool.unlock(str(body.get("password", "")))
                return self._send(dict(ok=ok, msg=msg))
            self._send(dict(error="unknown"), 404)
    return H


def main():
    global CONFIRM
    ap = argparse.ArgumentParser(description="FIZZY mining pool")
    ap.add_argument("--node", default="http://127.0.0.1:%d" % P.RPC_PORT, help="the pool's own FIZZY node")
    ap.add_argument("--host", default="0.0.0.0", help="0.0.0.0 = miners on other computers can connect")
    ap.add_argument("--port", type=int, default=POOL_PORT)
    ap.add_argument("--wallet", default=os.path.join(HERE, "wallet.json"), help="pool wallet (blocks pay it, it pays miners)")
    ap.add_argument("--datadir", default=os.path.join(HERE, "pool_data"))
    ap.add_argument("--fee", type=float, default=0.0, help="pool fee in percent (default 0)")
    ap.add_argument("--payout", type=float, default=1.0, help="minimum payout in FZY (default 1)")
    ap.add_argument("--password-stdin", action="store_true", help=argparse.SUPPRESS)
    ap.add_argument("--parent", type=int, default=0, help=argparse.SUPPRESS)   # started by FIZZY HQ: stop with it
    ap.add_argument("--confirm", type=int, default=CONFIRM, help=argparse.SUPPRESS)     # tests only (testnet)
    a = ap.parse_args()
    N.check_law()
    if a.parent:
        import fizzy_cpu
        fizzy_cpu.watch_parent(a.parent)
    if P.NETWORK == "testnet":
        CONFIRM = max(1, a.confirm)
    if not os.path.exists(a.wallet):
        raise SystemExit("No wallet found at %s - run START FIZZY.bat once first." % a.wallet)
    pw = None
    if W.is_encrypted(a.wallet):
        if a.password_stdin:
            pw = sys.stdin.readline().rstrip("\r\n")
        else:
            print("The pool pays miners from this wallet, so it needs the wallet password (kept in memory only).")
            pw = getpass.getpass("Wallet password (Enter = run without payouts): ")
    pool = Pool(a.node, a.wallet, a.datadir, a.fee, a.payout, pw or None)
    pw = None
    for _ in range(60):
        if pool.refresh_tip():
            break
        print("waiting for the FIZZY node at %s ..." % a.node, flush=True)
        time.sleep(2)
    srv = None
    while srv is None:                         # another pool already has the port (e.g. POOL.bat): wait for it
        try:
            srv = ThreadingHTTPServer((a.host, a.port), make_handler(pool))
        except OSError:
            print("Port %d is in use - another FIZZY pool is running on this PC. Waiting." % a.port, flush=True)
            time.sleep(15)
    threading.Thread(target=pool.loop, daemon=True).start()
    fizzy_notice.shared().start(fizzy_notice.print_sign)          # 2.2.2: upgrade sign when out of date
    print("FIZZY pool %s on %s:%d - node %s, height %d" % (VERSION, a.host, a.port, a.node, pool.tip["height"]), flush=True)
    print("Pool wallet %s, fee %.2f%%, payout from %s FZY, PPLNS %dx, %d confirmations" % (
        pool.address, a.fee, W.fmt(pool.payout_min), PPLNS_FACTOR, CONFIRM), flush=True)
    print("Payouts: %s" % ("ON" if pool.wallet else "OFF - " + pool.payout_note), flush=True)
    print("Miners connect with:  http://<this-computer's-IP>:%d" % a.port, flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        pool.save()


if __name__ == "__main__":
    main()
