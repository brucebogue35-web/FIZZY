"""FIZZY node v4: accounts + signed transfers, mempool, P2P relay/sync, reorg to the heaviest chain.
v12 security: transaction signatures are bound to the FIZZY chain (cannot be replayed on another coin
or test network), request bodies are size-limited, and peers must be plain http(s) URLs.
v13 (launch): built-in developer share of the block subsidy, median-time-past timestamps (stops
difficulty cheating), per-IP rate limiting, fork-point reorgs, seed nodes, fast trusted startup.
v14.1 (network): nodes find each other. Handshake (/hello) with call-back check, peer exchange (/peers),
same-genesis + self-connection checks, parallel peer probing, dead peers dropped, always listens for peers.
v15 (live peers): every node checks its peers every 3 seconds and says hello to them, so each node knows
who is connected right now in both directions (nodes behind a router included). /netpeers (local only)
gives the dashboards one entry per connected node: address, direction, height, version, ping, last seen.
v2.1 (fast sync): blocks come 500 at a time, the next batch downloads while this one is checked, proof-of-work
is checked on several CPU threads at once, each batch is written to disk in one go, and the fork point of a
reorg is found with one request (/hashes) instead of one request per block. Works with older nodes too.
/syncstatus (local only) tells the dashboards how far a sync has got. Consensus rules are unchanged.
v2.2 (security): checkpoints + a maximum reorg depth (stops history being rewritten with rented hash power),
signature cache (an attacker can no longer make the node re-check thousands of signatures per request),
strict payment format (no padded hex: stops chain bloat and txid tampering), peers that send invalid blocks are
banned for an hour, peer replies are size-capped, peer addresses from strangers must be public internet
addresses, and the local-only commands refuse requests from web pages. Consensus rules are unchanged.
v2.2.2 (protection, same as SHAME COIN and CRIM COIN): genesis lock (a changed copy refuses to start), every saved
block is fully re-checked at start-up (proof of work included: an edited chain.jsonl is caught), the chain file is
guarded while the node runs, every 1200th block becomes a local checkpoint, and the chain + pool balances are backed
up automatically outside the FIZZY folder (lost or edited blocks are restored from it). Consensus rules unchanged."""
import argparse
import hashlib
import json
import os
import random
import struct
import threading
import time
from concurrent.futures import ThreadPoolExecutor
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import fizzy_ed25519 as ed
import fizzy_guard as G
import fizzy_protect as PR
import params as P
from fizzyhash import fizzy_hash
import fizzyrx
from fizzy_version import VERSION as APP_VERSION
import fizzy_notice

ALGO_NAMES = {1: "fizzy", 2: "rx"}
ALGO_IDS = {"fizzy": 1, "rx": 2, "fizzyhash": 1, "randomx": 2, "rx/0": 2}


def pow_hash(version, hdr):
    """Proof-of-work hash: version 1 = FIZZYHASH, version 2 = RandomX (rx/0)."""
    return fizzyrx.light_hash(hdr) if version == 2 else fizzy_hash(hdr)


SYNC_BATCH = 500                                  # blocks per download (older nodes send at most 100: also fine)
VERIFY_THREADS = max(2, min(12, (os.cpu_count() or 4) - 2))   # all CPU threads minus 2, up to 12
_POOL = ThreadPoolExecutor(max_workers=VERIFY_THREADS, thread_name_prefix="verify")


def _hash_of_block(b):
    try:
        hdr = bytes.fromhex(b["header"])
        if len(hdr) != 80:
            return None
        return pow_hash(struct.unpack_from("<I", hdr)[0], hdr)
    except Exception:
        return None


def hash_blocks(blocks):
    """Proof-of-work hashes of many blocks at once on several CPU threads (the native hash code releases
    Python's lock, so this is truly parallel). Every hash is computed here, never taken from the peer."""
    if len(blocks) < 2:
        return [_hash_of_block(b) for b in blocks]
    return list(_POOL.map(_hash_of_block, blocks))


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
_HEX = set("0123456789abcdef")
_SIG_OK = {}                    # signature cache: payments already checked are not checked again (v2.2)
_SIG_LOCK = threading.Lock()


def _lower_hex(v, n):
    return isinstance(v, str) and len(v) == n and set(v) <= _HEX


def tx_is_standard(tx):
    """Relay policy (v2.2, not a chain rule): exactly the format a FIZZY wallet makes. Padded or upper-case hex
    would let anyone change a payment's txid or stuff megabytes into the chain without breaking its signature."""
    return isinstance(tx, dict) and _lower_hex(tx.get("pubkey"), 64) and _lower_hex(tx.get("sig"), 128) \
        and len(canon(tx)) <= P.MAX_TX_BYTES


def _sig_valid(pub, msg, sig):
    key = hashlib.sha256(pub + sig + msg).digest()
    if key in _SIG_OK:
        return True
    if not ed.verify(pub, msg, sig):
        return False
    with _SIG_LOCK:
        if len(_SIG_OK) > 100000:
            _SIG_OK.clear()
        _SIG_OK[key] = True
    return True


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
        if not _sig_valid(pub, tx_sign_bytes(tx), bytes.fromhex(tx["sig"])):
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
        self.auto_path = os.path.join(datadir, "auto_checkpoints.json") if datadir else None
        self.auto = {}                          # 2.2.2: local checkpoints, height -> block hash (every 1200th block)
        if self.path:
            PR.check_genesis(self.blocks[0]["hash"])
            os.makedirs(datadir, exist_ok=True)
            self.auto = self._read_auto()
            if os.path.exists(self.path):
                self._load_file()
            self._note_auto()

    # ----- 2.2.2 local checkpoints
    def _read_auto(self):
        try:
            with open(self.auto_path) as f:
                d = json.load(f)
            if d.get("genesis") != self.blocks[0]["hash"]:
                return {}
            return {int(h): str(v) for h, v in d.get("points", {}).items()
                    if int(h) > 0 and int(h) % P.AUTO_CHECKPOINT_EVERY == 0 and len(str(v)) == 64}
        except (OSError, ValueError, AttributeError, TypeError):
            return {}

    def _note_auto(self):
        """Note every 1200th block that is now buried deeper than a reorg can reach."""
        if not self.auto_path:
            return
        every, deep, changed = P.AUTO_CHECKPOINT_EVERY, self.height() - P.MAX_REORG, False
        for h in range(every, deep + 1, every):
            if h not in self.auto:
                self.auto[h] = self.blocks[h]["hash"]
                changed = True
        if changed:
            tmp = self.auto_path + ".tmp"
            with open(tmp, "w") as f:
                json.dump(dict(genesis=self.blocks[0]["hash"], every=every,
                               points={str(h): v for h, v in sorted(self.auto.items())}), f, indent=1)
            os.replace(tmp, self.auto_path)

    def conflicts_auto(self, blocks):
        """True if a block list disagrees with one of our local checkpoints."""
        return any(h < len(blocks) and blocks[h]["hash"] != v for h, v in self.auto.items())

    def _load_file(self):
        """Load the saved chain. v2.1: a duplicated line (same block written twice) is skipped, and any other bad
        line stops the load there: the good blocks are kept, the damaged file is backed up and rewritten clean,
        and the node starts (it gets any missing blocks from its peers or its backup) instead of refusing to run.
        v2.2.2: every saved block is fully re-checked, proof of work included, on several CPU threads. Before, the
        hash written in the file was trusted, so a block edited by hand could be loaded."""
        bad, lines, todo = "", 0, []
        with open(self.path) as f:
            for line in f:
                if not line.strip():
                    continue
                lines += 1
                try:
                    blk = json.loads(line)
                except ValueError:
                    bad = "unreadable line %d" % lines
                    break
                if not isinstance(blk, dict):
                    bad = "line %d is not a block" % lines
                    break
                todo.append((lines, blk))
        if len(todo) > 2000:
            print("Checking %d saved blocks (proof of work included)..." % len(todo), flush=True)
        seen, now = set(), time.time() + 10 ** 9
        for i in range(0, len(todo), 256):
            part = [b for _, b in todo[i:i + 256]]
            hashes = hash_blocks(part)
            stop = False
            for (ln, blk), hh in zip(todo[i:i + 256], hashes):
                h = blk.get("height")
                if isinstance(h, int) and 0 < h <= self.height() and self.blocks[h]["hash"] == blk.get("hash"):
                    bad = bad or "duplicate"                # same block written twice: skip it
                    continue
                if hh is None or hh.hex() != blk.get("hash"):
                    bad, stop = "line %d: block was edited (its contents do not match its hash)" % ln, True
                    break
                ok, err = self._add(blk, now, persist=False, prehash=hh)
                if not ok:
                    bad, stop = "line %d: %s" % (ln, err), True
                    break
            if stop:
                break
        if bad:
            backup = self.path + ".damaged-%d" % int(time.time())
            try:
                os.replace(self.path, backup)
            except OSError:
                backup = "(could not back up)"
            with open(self.path, "w") as f:
                for b in self.blocks[1:]:
                    f.write(json.dumps(b) + "\n")
            print("Chain file repaired (%s): kept %d good blocks, old file saved as %s" % (bad, self.height(), backup),
                  flush=True)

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
        remaining = sorted((t for t in self.mempool.values() if tx_is_standard(t)), key=lambda t: (-t["fee"], t["nonce"]))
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
            if not tx_is_standard(tx):
                return False, "non-standard payment format (padded hex or too large)"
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

    def _validate(self, blk, now, trusted=False, prehash=None):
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
            if trusted:
                hh = bytes.fromhex(blk["hash"])
            elif prehash is not None:          # computed by hash_blocks() on this computer from this header
                hh = prehash
            else:
                hh = pow_hash(H["version"], hdr)
            if len(hh) != 32 or int.from_bytes(hh, "big") > target_of(H["diff"]):
                return False, "insufficient work", None
            cp = P.CHECKPOINTS.get(h) or self.auto.get(h)
            if cp and hh.hex() != cp:
                return False, "checkpoint mismatch at height %d (not the real FIZZY chain)" % h, None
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

    def _add(self, blk, now, persist=True, trusted=False, prehash=None, out=None):
        with self.lock:
            ok, err, st = self._validate(blk, now, trusted, prehash)
            if not ok:
                return False, err
            clean = dict(height=blk["height"], header=blk["header"], hash=blk["hash"], txs=blk["txs"])
            self.bal, self.nonce = st[0], st[1]
            self.work += st[2]
            self.blocks.append(clean)
            self.algo_heights[st[3]].append(len(self.blocks) - 1)
            if out is not None:
                out.append(json.dumps(clean) + "\n")
            elif persist and self.path:
                with open(self.path, "a") as f:
                    f.write(json.dumps(clean) + "\n")
            if self.auto_path and persist and (len(self.blocks) - 1 - P.MAX_REORG) % P.AUTO_CHECKPOINT_EVERY == 0:
                self._note_auto()
            return True, clean["hash"]

    def submit(self, blk):
        with self.lock:
            r = self._add(blk, time.time())
            if r[0]:
                self._purge_mempool()
            return r

    def submit_batch(self, blks, hashes=None):
        """Add many blocks in order (sync). Proof-of-work hashes come from hash_blocks(); one disk write and one
        mempool clean-up per batch. Returns how many were added and the first error (or "")."""
        if hashes is None:
            hashes = hash_blocks(blks)
        added, err, lines = 0, "", []
        with self.lock:
            now = time.time()
            for b, hh in zip(blks, hashes):
                if hh is None:
                    err = "malformed block"
                    break
                ok, msg = self._add(b, now, prehash=hh, out=lines)
                if not ok:
                    err = msg
                    break
                added += 1
            if lines and self.path:
                with open(self.path, "a") as f:
                    f.write("".join(lines))
            if added:
                self._purge_mempool()
        return added, err

    def replace(self, new):
        """Switch to a heavier chain. v2.1.1: payments from our replaced blocks go back in the queue (the new chain
        confirms them again) instead of disappearing. Returns False if our chain caught up meanwhile."""
        with self.lock:
            if new.work <= self.work:
                return False
            if self.conflicts_auto(new.blocks):    # 2.2.2: never give up a block this node has checkpointed
                print("WARNING: refused a chain that conflicts with a local checkpoint", flush=True)
                return False
            fork = 0
            while (fork < min(len(self.blocks), len(new.blocks))
                   and self.blocks[fork]["hash"] == new.blocks[fork]["hash"]):
                fork += 1
            for b in self.blocks[fork:]:
                for t in b["txs"][1:]:
                    self.mempool.setdefault(txid(t).hex(), t)       # already in the new chain or not payable: purged below
            self.blocks, self.bal, self.nonce, self.work = new.blocks, new.bal, new.nonce, new.work
            self.algo_heights = new.algo_heights
            if self.path:
                with open(self.path, "w") as f:
                    for b in self.blocks[1:]:
                        f.write(json.dumps(b) + "\n")
            self._note_auto()
            self._purge_mempool()
            return True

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
        return json.loads(G.read_limited(r))


BANNED = {}                     # peer url -> time the ban ends (v2.2: peers that sent invalid blocks)
_BAN_LOCK = threading.Lock()


def ban(peer, why):
    with _BAN_LOCK:
        first = peer not in BANNED or BANNED[peer] < time.time()
        BANNED[peer] = time.time() + P.BAN_SECONDS
    if first:
        print("peer %s banned for %d min: %s" % (peer, P.BAN_SECONDS // 60, str(why)[:100]), flush=True)


def is_banned(peer):
    with _BAN_LOCK:
        until = BANNED.get(peer)
        if until and until < time.time():
            del BANNED[peer]
            return False
        return bool(until)


def _bad_block_error(err):
    """Errors that prove the peer sent a block no honest node would send (not just an old or racing one)."""
    return bool(err) and not err.startswith(("stale", "bad time"))


SYNC = dict(active=False, peer="", start=0, target=0, height=0, since=0.0, blocks=0, rate=0.0, last="", last_done=0.0)


def fetch_blocks(peer, start, count=SYNC_BATCH):
    return http_json("%s/blocks?from=%d&count=%d" % (peer, start, count), timeout=30)


def fork_point(chain, peer):
    """Highest height where our block equals the peer's (0 = genesis). Checks back at most 2000 blocks.
    v2.1: one /hashes request covers the whole range; older peers are asked block by block as before."""
    h = min(chain.height(), http_json(peer + "/info")["height"])
    stop = max(0, h - 2000)
    try:
        hs = http_json("%s/hashes?from=%d&count=%d" % (peer, stop, h - stop + 1), timeout=30)
        if isinstance(hs, list) and len(hs) == h - stop + 1:
            for i in range(h, stop - 1, -1):
                if hs[i - stop] == chain.blocks[i]["hash"]:
                    return i
            return None
    except Exception:
        pass
    while h > stop:
        try:
            if http_json("%s/block/%d" % (peer, h))["hash"] == chain.blocks[h]["hash"]:
                return h
        except Exception:
            return None
        h -= 1
    return h if h == 0 else None


class _Prefetch:
    """Downloads the next batch while the current one is being checked."""

    def __init__(self, peer, start):
        self.peer = peer
        self._start(start)

    def _start(self, start):
        self.at, self.res = start, {}

        def run(r=self.res, at=start):
            try:
                r["blks"] = fetch_blocks(self.peer, at)
            except Exception as e:
                r["err"] = e
        self.t = threading.Thread(target=run, daemon=True)
        self.t.start()

    def get(self, start):
        if start != self.at:                    # the chain moved some other way: fetch what is needed now
            self._start(start)
        self.t.join()
        if "err" in self.res:
            raise self.res["err"]
        return self.res.get("blks") or []

    def next(self, start):
        self._start(start)


CHUNK = 64                      # v2.2: proof-of-work is checked 64 blocks at a time, so a peer sending junk wastes little


def apply_from(chain, peer, start, target_work, stop_at=None):
    """Pipelined download + parallel proof-of-work check + batched apply. Returns blocks added."""
    added, pf = 0, _Prefetch(peer, start)
    while chain.work < target_work:
        blks = pf.get(start)
        if not isinstance(blks, list) or not blks:
            break
        blks = blks[:SYNC_BATCH]
        if len(blks) >= 100:                    # a full batch: start downloading the next one right away
            pf.next(start + len(blks))
        n, err = 0, ""
        for i in range(0, len(blks), CHUNK):
            part = blks[i:i + CHUNK]
            k, err = chain.submit_batch(part, hash_blocks(part))
            n += k
            if err or k < len(part):
                break
        if _bad_block_error(err):
            ban(peer, err)
        added += n
        SYNC["blocks"] += n
        SYNC["height"] = chain.height()
        el = time.time() - SYNC["since"]
        SYNC["rate"] = SYNC["blocks"] / el if el > 0 else 0.0
        if err or n < len(blks):
            SYNC["last"] = err
            break
        start = chain.height() + 1
        if len(blks) < 100 or (stop_at and chain.height() >= stop_at):
            if chain.work >= target_work:
                break
    return added


def full_replay(chain, peer):
    """Reorg: copy our blocks up to the fork point (already verified, no re-hash), then verify the peer's blocks."""
    fp = fork_point(chain, peer)
    if fp is None:
        return False
    depth = chain.height() - fp
    if depth > P.MAX_REORG:                 # v2.2: refuse to rewrite more than MAX_REORG blocks of history
        msg = "refused a %d-block reorg from %s (limit %d) - possible 51%% attack" % (depth, peer, P.MAX_REORG)
        print("WARNING: " + msg, flush=True)
        SYNC["last"] = msg
        ban(peer, "tried a %d-block reorg" % depth)
        return False
    if P.CHECKPOINTS and fp < max(P.CHECKPOINTS) <= chain.height():
        ban(peer, "chain conflicts with a checkpoint")
        return False
    if chain.auto and fp < max(chain.auto):  # 2.2.2: local checkpoints (every 1200th block) are never rewritten
        ban(peer, "chain conflicts with a local checkpoint")
        return False
    new = Chain(None)
    with chain.lock:
        mine = chain.blocks[1:fp + 1]
    for b in mine:
        if not new._add(dict(b), time.time() + 10 ** 9, persist=False, trusted=True)[0]:
            return False
    try:
        info = http_json(peer + "/info")
    except Exception:
        return False
    apply_from(new, peer, fp + 1, info.get("work", 0))
    return chain.replace(new)              # only switches if the new chain is still heavier


def sync_from(chain, peer, info=None):
    info = info or http_json(peer + "/info")
    if info.get("work", 0) <= chain.work:
        return
    SYNC.update(active=True, peer=peer, start=chain.height(), target=int(info.get("height", 0)), since=time.time(),
                blocks=0, rate=0.0, last="")
    try:
        apply_from(chain, peer, chain.height() + 1, info["work"])
        if chain.work < info["work"]:
            full_replay(chain, peer)
    finally:
        SYNC.update(active=False, height=chain.height(), last_done=time.time())
        el = time.time() - SYNC["since"]
        if SYNC["blocks"] >= 20:
            print("synced %d blocks from %s in %.1fs (%.0f blocks/s)" % (SYNC["blocks"], peer, el,
                                                                         SYNC["blocks"] / max(el, 1e-9)), flush=True)


NET_VERSION = APP_VERSION   # shown to peers (was "1.2" in 1.0.x); not a chain rule
MAX_PEERS = 64           # peers a node keeps
PEX_INTERVAL = 60        # seconds between asking peers for their peer lists
DROP_AFTER = 6           # failed contacts in a row before a discovered peer is forgotten (seeds are never forgotten)
PROBE_TIMEOUT = 5
PEER_REFRESH = 3         # seconds between live peer checks (dashboards show this)
INBOUND_TIMEOUT = 15     # an inbound node that has not said hello for this long is shown as gone
RETRY_CALLBACK = 60      # seconds before calling back an inbound node again that we could not reach


def norm_url(url):
    url = str(url).strip().rstrip("/")
    if not url.startswith(("http://", "https://")) or len(url) > 200 or any(c in url for c in " \r\n\t\"'<>`\\"):
        return None
    return url


class Node:
    def __init__(self, datadir, peers, port=P.RPC_PORT, public=False, backup_dir=None):
        self.chain = Chain(datadir)
        self.genesis = self.chain.blocks[0]["hash"]
        self.protect = PR.Protector(self.chain, backup_dir, hash_blocks) if (backup_dir and datadir) else None
        if self.protect:
            self.protect.restore()
        self.node_id = "%016x" % random.getrandbits(64)     # new each start; spots connections to ourselves
        self.port, self.public = port, public
        self.lock = threading.Lock()
        self.fixed = {u for u in map(norm_url, peers) if u}  # seeds + peers the owner typed: never forgotten
        self.peers = {}                                     # url -> {"ok": bool, "fails": int, "height": int}
        self.selfurls, self.trying = set(), set()
        self.peerfile = os.path.join(datadir, "peers.json") if datadir else None
        saved = []
        if self.peerfile and os.path.exists(self.peerfile):
            try:
                saved = json.load(open(self.peerfile))
            except Exception:
                saved = []
        for u in list(self.fixed) + [norm_url(x) for x in saved if isinstance(x, str)]:
            if u and len(self.peers) < MAX_PEERS:
                self.peers.setdefault(u, dict(ok=False, fails=0, height=-1))
        self.wake = threading.Event()
        self.last_pex = 0
        self.solo = {}          # 2.2.2: (ip, address) -> {"version","last","algo"} solo miners asking this node for work
        self.inbound = {}       # node_id -> {"ip","port","height","version","last_seen","public"} (nodes that say hello to us)
        self.callback_tried = {}
        self.probing = set()

    # ----- peer bookkeeping
    def good_peers(self):
        with self.lock:
            return sorted(u for u, st in self.peers.items() if st["ok"])

    def all_peers(self):
        with self.lock:
            return list(self.peers)

    def save_peers(self):
        if not self.peerfile:
            return
        try:
            with self.lock:
                keep = sorted(u for u, st in self.peers.items() if st["ok"] or u in self.fixed)
            json.dump(keep, open(self.peerfile, "w"))
        except Exception:
            pass

    def check_peer(self, url):
        """Contact a peer. Returns its /info if it is a FIZZY node on our exact chain and not ourselves, else None."""
        info = http_json(url + "/info", timeout=PROBE_TIMEOUT)
        if info.get("name") != P.NAME or info.get("network") != P.NETWORK:
            raise ValueError("not a FIZZY %s node" % P.NETWORK)
        if info.get("node_id") == self.node_id:
            raise LookupError("self")
        g = info.get("genesis") or http_json(url + "/block/0", timeout=PROBE_TIMEOUT).get("hash")   # older nodes
        if g != self.genesis:
            raise ValueError("different genesis block (other chain)")
        return info

    def hello(self, url):
        """Tell a peer we exist and are connected. Public nodes also give their port so the peer can connect back;
        nodes behind a router send port 0 (older nodes ignore those, newer ones list them as inbound)."""
        try:
            http_json(url + "/hello", dict(port=self.port if self.public else 0, node_id=self.node_id,
                                           genesis=self.genesis, height=self.chain.height(), version=NET_VERSION),
                      timeout=PROBE_TIMEOUT)
        except Exception:
            pass

    def probe(self, url):
        """Check one peer, update its state, return its info or None."""
        t0 = time.time()
        try:
            info = self.check_peer(url)
        except LookupError:
            with self.lock:
                self.peers.pop(url, None)
                self.selfurls.add(url)
                self.fixed.discard(url)
            print("peer %s is this node itself - skipped" % url, flush=True)
            return None
        except Exception as e:
            with self.lock:
                st = self.peers.get(url)
                if st is None:
                    return None
                was_ok = st["ok"]
                st["ok"], st["fails"] = False, st["fails"] + 1
                drop = url not in self.fixed and (st["fails"] >= DROP_AFTER or isinstance(e, ValueError))
                if drop:
                    del self.peers[url]
            if was_ok or drop:
                print("peer %s %s (%s)" % (url, "dropped" if drop else "lost", str(e)[:80]), flush=True)
            if drop:
                self.save_peers()
            return None
        with self.lock:
            st = self.peers.get(url)
            if st is None:
                return None
            new = not st["ok"]
            st.update(ok=True, fails=0, height=info.get("height", -1), work=info.get("work", 0),
                      version=str(info.get("version") or "1.0")[:12], node_id=str(info.get("node_id") or "")[:16],
                      ping_ms=int((time.time() - t0) * 1000), last_seen=time.time())
        if new:
            print("connected to peer %s (height %s)" % (url, info.get("height")), flush=True)
            self.save_peers()
        self.hello(url)
        return info

    def try_add(self, url, manual=False):
        """Check a new peer address and keep it if it is a working FIZZY node on our chain."""
        url = norm_url(url)
        if not url or (not manual and is_banned(url)):
            return False
        with self.lock:
            if url in self.selfurls or url in self.trying:
                return False
            if url in self.peers:
                if manual:
                    self.fixed.add(url)
                return True
            if len(self.peers) >= MAX_PEERS:
                return False
            self.trying.add(url)
        try:
            try:
                self.check_peer(url)
            except LookupError:
                with self.lock:
                    self.selfurls.add(url)
                return False
            except Exception:
                if not manual:
                    return False
            with self.lock:
                self.peers.setdefault(url, dict(ok=False, fails=0, height=-1))
                if manual:
                    self.fixed.add(url)
            self.probe(url)
            self.wake.set()
            return True
        finally:
            with self.lock:
                self.trying.discard(url)

    def add_peer(self, url):
        return self.try_add(url, manual=True)

    def on_hello(self, ip, body):
        """A node says hello: build its address from the IP it connected from + the port it listens on,
        then call it back to prove it is reachable and on our chain before keeping it."""
        try:
            port = int(body.get("port", 0))
        except (TypeError, ValueError):
            return False
        nid = str(body.get("node_id") or "")[:16]
        if not 0 <= port < 65536 or nid == self.node_id or body.get("genesis") not in (None, self.genesis):
            return False
        if ip.startswith("::ffff:"):
            ip = ip[7:]
        local = ip in ("127.0.0.1", "::1", "localhost") or ip.startswith("127.")
        if nid:
            try:
                height = int(body.get("height", -1))
            except (TypeError, ValueError):
                height = -1
            with self.lock:
                if nid in self.inbound or len(self.inbound) < MAX_PEERS * 4:
                    self.inbound[nid] = dict(ip=ip, port=port, height=height, last_seen=time.time(),
                                             version=str(body.get("version") or "1.0")[:12], public=port > 0)
        if port == 0 or local:
            return bool(nid)
        url = "http://%s:%d" % (("[%s]" % ip) if ":" in ip else ip, port)
        with self.lock:
            known = url in self.peers or url in self.selfurls
            recent = time.time() - self.callback_tried.get(url, 0) < RETRY_CALLBACK
            if not known and not recent:
                self.callback_tried[url] = time.time()
                if len(self.callback_tried) > 4096:
                    self.callback_tried.clear()
        if not known and not recent:
            threading.Thread(target=self.try_add, args=(url,), daemon=True).start()
        return True

    def net_peers(self):
        """One entry per node connected to us right now (outbound, inbound or both) for the dashboards."""
        now = time.time()
        out, ids = [], {}
        with self.lock:
            for nid in [k for k, v in self.inbound.items() if now - v["last_seen"] > INBOUND_TIMEOUT * 20]:
                del self.inbound[nid]                       # long gone: forget
            for u, st in sorted(self.peers.items()):
                e = dict(addr=u, dir="out", connected=st["ok"], height=st.get("height", -1),
                         version=st.get("version", ""), ping_ms=st.get("ping_ms"), seed=u in self.fixed,
                         seen=round(now - st["last_seen"], 1) if st.get("last_seen") else None)
                out.append(e)
                if st.get("node_id"):
                    if st["node_id"] in ids:                # same node under two addresses (name + IP): list it once
                        if st["ok"] and not ids[st["node_id"]]["connected"]:
                            ids[st["node_id"]].update(e)
                        out.pop()
                        continue
                    ids[st["node_id"]] = e
            for nid, v in sorted(self.inbound.items(), key=lambda kv: kv[1]["ip"]):
                live = now - v["last_seen"] <= INBOUND_TIMEOUT
                if nid in ids:                              # we connect to it and it connects to us
                    if live:
                        ids[nid]["dir"] = "both"
                    continue
                if not live:
                    continue
                host = ("[%s]" % v["ip"]) if ":" in v["ip"] else v["ip"]
                out.append(dict(addr=("http://%s:%d" % (host, v["port"])) if v["port"] else host + " (behind router)",
                                dir="in", connected=True, height=v["height"], version=v["version"], ping_ms=None,
                                seed=False, seen=round(now - v["last_seen"], 1)))
        out.sort(key=lambda e: (not e["connected"], e["addr"]))
        with self.lock:
            solo = [dict(ip=k[0], address=k[1], version=v["version"] or "older", algo=v["algo"],
                         seen=round(now - v["last"], 1), online=now - v["last"] < 180)
                    for k, v in self.solo.items() if now - v["last"] < 86400]
        solo.sort(key=lambda m: m["seen"])
        return dict(node_id=self.node_id, height=self.chain.height(), public=self.public, port=self.port,
                    version=NET_VERSION, refresh=PEER_REFRESH, peers=out, solo_miners=solo,
                    connected=sum(1 for e in out if e["connected"]))

    def _probe_once(self, url):
        try:
            self.probe(url)
        finally:
            with self.lock:
                self.probing.discard(url)

    def peer_loop(self):
        """Every PEER_REFRESH seconds: check every peer at once and say hello, so connections stay live."""
        while True:
            start = time.time()
            for u in self.all_peers():
                with self.lock:
                    if u in self.probing:          # a slow/dead peer is still being checked: don't pile up
                        continue
                    self.probing.add(u)
                threading.Thread(target=self._probe_once, args=(u,), daemon=True).start()
            time.sleep(min(PEER_REFRESH, 1.5))     # let fast peers answer before checking who is ahead
            with self.lock:
                ahead = any(st["ok"] and st.get("work", 0) > self.chain.work and not is_banned(u)
                            for u, st in self.peers.items())
            if ahead:
                self.wake.set()                             # a peer has more work: sync now
            time.sleep(max(0.2, PEER_REFRESH - (time.time() - start)))

    def peer_exchange(self):
        """Ask working peers who they know, and try those nodes."""
        found = set()
        for p in self.good_peers():
            try:
                lst = http_json(p + "/peers", timeout=PROBE_TIMEOUT).get("peers", [])
                found |= {u for u in map(norm_url, lst[:MAX_PEERS]) if u}
            except Exception:
                pass
        known = set(self.all_peers()) | self.selfurls
        found = {u for u in found - known if not is_banned(u) and G.public_url(u)}    # v2.2: no LAN probing
        for u in list(found)[:16]:
            threading.Thread(target=self.try_add, args=(u,), daemon=True).start()

    def broadcast(self, path, obj):
        def post(p):
            try:
                http_json(p + path, obj, timeout=PROBE_TIMEOUT)
            except Exception:
                pass
        for p in self.good_peers():
            if not is_banned(p):
                threading.Thread(target=post, args=(p,), daemon=True).start()

    def sync_loop(self):
        first = True
        while True:
            if not first:
                self.wake.wait(P.SYNC_INTERVAL)
            first = False
            self.wake.clear()
            # peer_loop keeps every peer's work fresh (every 3 s); sync from the ones ahead of us, most work first
            with self.lock:
                ahead = sorted(((st.get("work", 0), u) for u, st in self.peers.items() if st["ok"]), key=lambda x: -x[0])
            for work, u in ahead:
                if work <= self.chain.work:
                    break
                if is_banned(u):
                    continue
                try:
                    sync_from(self.chain, u)
                except Exception as e:
                    SYNC.update(active=False, last=str(e)[:120])
            with self.lock:                     # still behind someone (new blocks arrived meanwhile): go again now
                if any(st["ok"] and st.get("work", 0) > self.chain.work and not is_banned(u)
                       for u, st in self.peers.items()):
                    self.wake.set()
            if time.time() - self.last_pex > PEX_INTERVAL:
                self.last_pex = time.time()
                threading.Thread(target=self.peer_exchange, daemon=True).start()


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
            try:
                self.end_headers()
                self.wfile.write(data)
            except (ConnectionAbortedError, ConnectionResetError, BrokenPipeError):
                pass                       # the other side gave up waiting: nothing to do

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
                                mempool=len(chain.mempool), peers=node.good_peers(), genesis=node.genesis,
                                node_id=node.node_id, version=NET_VERSION, upgrade=fizzy_notice.shared().get()))
            elif path == "/upgrade":
                self._send(fizzy_notice.shared().get())
            elif path == "/work":
                if not valid_address(q.get("address", "")):
                    return self._send(dict(error="bad address"), 400)
                algo = ALGO_IDS.get(q.get("algo", "fizzy").lower())
                if not algo:
                    return self._send(dict(error="unknown algo, use fizzy or rx"), 400)
                v = str(q.get("v", ""))[:12]
                if q.get("pool") != "1":         # 2.2.2: remember solo miners for the owner's admin page (not pools)
                    with node.lock:
                        node.solo[(self.client_address[0], q["address"])] = dict(
                            version=v if fizzy_notice.vtuple(v) != (0,) else "", last=time.time(),
                            algo=q.get("algo", "")[:8])
                        if len(node.solo) > 2000:
                            for k in sorted(node.solo, key=lambda k: node.solo[k]["last"])[:500]:
                                del node.solo[k]
                self._send(chain.template(q["address"], algo))
            elif path == "/blocks":
                try:
                    s, c = int(q.get("from", 1)), max(0, min(SYNC_BATCH, int(q.get("count", 100))))
                    self._send(chain.blocks[max(s, 1):max(s, 1) + c])
                except ValueError:
                    self._send(dict(error="bad range"), 400)
            elif path == "/tip":                 # tiny and cheap: miners poll it every second to drop stale work
                t = chain.tip
                self._send(dict(height=t["height"], hash=t["hash"]))
            elif path == "/hashes":
                try:
                    s, c = max(0, int(q.get("from", 0))), max(0, min(5000, int(q.get("count", 1000))))
                    with chain.lock:
                        self._send([b["hash"] for b in chain.blocks[s:s + c]])
                except ValueError:
                    self._send(dict(error="bad range"), 400)
            elif path == "/syncstatus":
                if not G.local_request(self, node.port):
                    return self._send(dict(error="local only"), 403)
                with node.lock:
                    best = max([st.get("height", -1) for st in node.peers.values() if st["ok"]] +
                               [v["height"] for v in node.inbound.values()
                                if time.time() - v["last_seen"] <= INBOUND_TIMEOUT] + [-1])
                self._send(dict(SYNC, height=chain.height(), best_peer_height=best,
                                behind=max(0, best - chain.height()), verify_threads=VERIFY_THREADS,
                                batch=SYNC_BATCH))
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
                self._send(dict(peers=node.good_peers()))
            elif path == "/protection":                # 2.2.2: genesis, checkpoints and backup report
                if not G.local_request(self, node.port):
                    return self._send(dict(error="local only"), 403)
                self._send(node.protect.audit() if node.protect else dict(ok=None, backups="off"))
            elif path == "/netpeers":
                if not G.local_request(self, node.port):
                    return self._send(dict(error="local only"), 403)
                self._send(node.net_peers())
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
            elif self.path == "/hello":
                ok = node.on_hello(self.client_address[0], body if isinstance(body, dict) else {})
                self._send(dict(ok=ok, node_id=node.node_id, genesis=node.genesis, height=chain.height(),
                                version=NET_VERSION))
            elif self.path == "/addpeer":
                if not G.local_request(self, node.port, command=True):
                    return self._send(dict(error="local only"), 403)
                ok = node.add_peer(str(body.get("peer", ""))) if isinstance(body, dict) else False
                self._send(dict(ok=ok), 200 if ok else 400)
            else:
                self._send(dict(error="unknown"), 404)
    return H


_LOCKS = []


def lock_datadir(datadir):
    """Only one node may use a data folder. A second node waits here, BEFORE reading the chain, so it can never
    write blocks from an old copy of the chain (that is how a block got written twice in 2.1.0's first build)."""
    os.makedirs(datadir, exist_ok=True)
    f = open(os.path.join(datadir, "node.lock"), "a+")
    warned = False
    while True:
        try:
            if os.name == "nt":
                import msvcrt
                f.seek(0)
                msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(f.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            _LOCKS.append(f)
            return
        except OSError:
            if not warned:
                print("Another FIZZY node is using %s - waiting; this node takes over when that one stops." % datadir,
                      flush=True)
                warned = True
            time.sleep(5)


def main():
    ap = argparse.ArgumentParser(description="FIZZY node")
    ap.add_argument("--datadir", default="fizzy_data")
    ap.add_argument("--port", type=int, default=P.RPC_PORT)
    ap.add_argument("--host", default="127.0.0.1", help="use 0.0.0.0 to accept miners and peers from other machines")
    ap.add_argument("--parent", type=int, default=0, help=argparse.SUPPRESS)
    ap.add_argument("--peers", nargs="*", default=[], help="peer node URLs, e.g. http://192.168.1.20:8645")
    ap.add_argument("--no-seeds", action="store_true", help="do not connect to the built-in seed nodes")
    ap.add_argument("--backup-dir", default=None, help="where automatic backups go (default: <user folder>/FIZZY_BACKUPS)")
    ap.add_argument("--no-backup", action="store_true", help="turn automatic backups off")
    a = ap.parse_args()
    if not a.no_seeds:
        a.peers = list(a.peers) + [s for s in P.SEEDS if s.rstrip("/") not in
                                   ("http://127.0.0.1:%d" % a.port, "http://localhost:%d" % a.port)]
    if a.parent:
        import fizzy_cpu
        fizzy_cpu.watch_parent(a.parent)
    check_law()
    PR.check_genesis(make_genesis()["hash"])
    lock_datadir(a.datadir)
    if a.host != "127.0.0.1" and os.name == "nt":
        try:                                   # public node: keep Windows awake while it runs
            import ctypes
            ctypes.windll.kernel32.SetThreadExecutionState(0x80000001)
        except Exception:
            pass
    backup_dir = None
    if not a.no_backup:
        official = P.NETWORK == "mainnet" and make_genesis()["hash"] == getattr(P, "MAINNET_GENESIS_HASH", "")
        backup_dir = a.backup_dir or (PR.default_dir() if official or os.environ.get("FIZZY_BACKUP_DIR") else None)
    node = Node(a.datadir, a.peers, a.port, public=a.host not in ("127.0.0.1", "localhost"), backup_dir=backup_dir)
    server, warned = None, False
    while server is None:                      # another FIZZY node (e.g. HQ's) already has the port: wait for it
        try:
            server = ThreadingHTTPServer((a.host, a.port), make_handler(node))
        except OSError:
            if not warned:
                print("Port %d is already in use - another FIZZY node is running on this PC. "
                      "Waiting; this node takes over when that one stops." % a.port, flush=True)
                warned = True
            time.sleep(10)
    threading.Thread(target=node.sync_loop, daemon=True).start()
    threading.Thread(target=node.peer_loop, daemon=True).start()
    if node.protect:
        def protect_loop():
            while True:
                node.protect.run_once()
                time.sleep(P.BACKUP_EVERY)
        threading.Thread(target=protect_loop, daemon=True).start()
    print("FIZZY %s node: height %d, %d known peers, listening on %s:%d" % (P.NETWORK, node.chain.height(),
                                                                           len(node.all_peers()), a.host, a.port), flush=True)
    if not node.public:
        print("Local-only mode: other nodes cannot connect in. Use --host 0.0.0.0 to accept peers.", flush=True)
    if P.DEV_ADDRESS:
        print("Developer share: %.2f%% of each block subsidy to %s" % (P.DEV_FEE_BP / 100, P.DEV_ADDRESS), flush=True)
    au = node.protect.audit() if node.protect else None
    print("Protection: genesis %s, %d official + %d local checkpoints (every %d blocks), reorg limit %d, backups %s"
          % ("LOCKED" if (au or {}).get("genesis_ok", True) else "WRONG", len(P.CHECKPOINTS), len(node.chain.auto),
             P.AUTO_CHECKPOINT_EVERY, P.MAX_REORG, ("every %d min to %s" % (P.BACKUP_EVERY // 60, node.protect.dir))
             if node.protect else "OFF"), flush=True)
    fizzy_notice.shared().start(fizzy_notice.print_sign)          # 2.2.2: upgrade sign when out of date
    server.serve_forever()


if __name__ == "__main__":
    main()
