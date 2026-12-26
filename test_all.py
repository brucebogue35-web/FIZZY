"""Self-test. Run: python test_all.py   (needs the native build for the hash test and sync tests)"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request

import fizzy_ed25519 as ed
import fizzyhash as F

ok = True


def check(name, cond):
    global ok
    print("%-48s %s" % (name, "OK" if cond else "FAILED"))
    ok &= bool(cond)


# 1. Ed25519 RFC 8032 test vector 1 + tamper check
sk = bytes.fromhex("9d61b19deffd5a60ba844af492ec2cc44449c5697b326919703bac031cae7f60")
pk = ed.public_key(sk)
sig = ed.sign(sk, b"")
check("ed25519 RFC8032 public key", pk.hex() == "d75a980182b10ab7d54bfed3c964073a0ee172f3daa62325af021a68f707511a")
check("ed25519 RFC8032 signature", sig.hex().startswith("e5564300c360ac729086e2cc806e828a"))
check("ed25519 verify good / reject bad", ed.verify(pk, b"", sig) and not ed.verify(pk, b"x", sig))

# 1b. encrypted wallet
import fizzy_wallet as W0
_t = tempfile.mkdtemp()
_w = W0.new_wallet(os.path.join(_t, "e.json"), "pw123")
check("encrypted wallet has no plain secret", "secret" not in json.load(open(os.path.join(_t, "e.json"))))
_l = W0.load_wallet(os.path.join(_t, "e.json"), "pw123")
check("encrypted wallet opens + signs",
      ed.verify(bytes.fromhex(_l["pubkey"]), b"m", ed.sign(bytes.fromhex(_l["secret"]), b"m")))
try:
    W0.load_wallet(os.path.join(_t, "e.json"), "wrong")
    check("wrong password rejected", False)
except ValueError:
    check("wrong password rejected", True)
shutil.rmtree(_t, ignore_errors=True)

# 1c. ChaCha20-Poly1305 against the official RFC 8439 test vectors
import fizzy_crypto as C
_pt = b"Ladies and Gentlemen of the class of '99: If I could offer you only one tip for the future, sunscreen would be it."
_k, _n, _aad = bytes(range(0x80, 0xa0)), bytes.fromhex("070000004041424344454647"), bytes.fromhex("50515253c0c1c2c3c4c5c6c7")
_ct = C.aead_encrypt(_k, _n, _pt, _aad)
check("chacha20-poly1305 RFC8439 2.8.2 ciphertext", _ct[:16].hex() == "d31a8d34648e60db7b86afbc53ef7ec2")
check("chacha20-poly1305 RFC8439 2.8.2 tag", _ct[-16:].hex() == "1ae10b594f09e26a7e902ecbd0600691")
check("poly1305 RFC8439 2.5.2", C.poly1305(bytes.fromhex(
    "85d6be7857556d337f4452fe42d506a80103808afb0db2fd4abff6af4149f51b"), b"Cryptographic Forum Research Group").hex()
    == "a8061dc1305136c6c22b8baf0c0127a9")
_bad = bytearray(_ct); _bad[5] ^= 1
try:
    C.aead_decrypt(_k, _n, bytes(_bad), _aad); check("tampered ciphertext rejected", False)
except ValueError:
    check("tampered ciphertext rejected", True)

# 1d. wallet v2: format, upgrades from plain and v1, backup, password change
_t = tempfile.mkdtemp()
_p = os.path.join(_t, "w.json")
W0.new_wallet(_p, "longpassword1")
_j = json.load(open(_p))
check("new wallet uses v2 chacha20-poly1305", _j["enc"].get("v") == 2 and _j["enc"]["cipher"] == "chacha20-poly1305")
_plain = os.path.join(_t, "plain.json")
_pw = W0.new_wallet(_plain)
_sec = json.load(open(_plain))["secret"]
W0.set_password(_plain, "anotherpass1")
_j = json.load(open(_plain))
check("plain wallet encrypts, secret gone from file", "secret" not in _j and _sec not in open(_plain).read())
check("encrypted wallet keeps same address", W0.load_wallet(_plain, "anotherpass1")["address"] == _pw["address"])
# build an old v1-format wallet exactly as v11 wrote it, then upgrade it
import hashlib as _hl, hmac as _hm
_s1 = os.urandom(32); _salt, _non = os.urandom(16), os.urandom(16)
_key = _hl.scrypt(b"oldpass", salt=_salt, n=2 ** 15, r=8, p=1, dklen=64, maxmem=2 ** 27)
_c1 = bytes(a ^ b for a, b in zip(_s1, W0._v1_keystream(_key[:32], _non, 32)))
_v1 = os.path.join(_t, "v1.json")
json.dump({"pubkey": ed.public_key(_s1).hex(), "address": W0.addr_from_pub(ed.public_key(_s1)),
           "enc": {"salt": _salt.hex(), "nonce": _non.hex(), "ct": _c1.hex(),
                   "mac": _hm.new(_key[32:], _non + _c1, _hl.sha256).hexdigest()}}, open(_v1, "w"))
check("old v1 wallet still opens", W0.load_wallet(_v1, "oldpass")["secret"] == _s1.hex())
W0.set_password(_v1, "newpassword1", "oldpass")
check("v1 wallet upgraded to v2", json.load(open(_v1))["enc"]["v"] == 2
      and W0.load_wallet(_v1, "newpassword1")["secret"] == _s1.hex())
_pl2 = os.path.join(_t, "plain2.json"); W0.new_wallet(_pl2)
try:
    W0.backup(_pl2, _t); check("backup refuses a plain wallet", False)
except ValueError:
    check("backup refuses a plain wallet", True)
_b = W0.backup(_p, _t)
check("encrypted backup opens with password", W0.load_wallet(_b, "longpassword1")["address"] == json.load(open(_p))["address"])
shutil.rmtree(_t, ignore_errors=True)

# 1e. signatures bound to FIZZY: a signature over the bare tx (no FIZZY domain tag) is invalid
import fizzy_node as N
_w = {"secret": os.urandom(32).hex()}
_w["pubkey"] = ed.public_key(bytes.fromhex(_w["secret"])).hex(); _w["address"] = N.addr_from_pub(bytes.fromhex(_w["pubkey"]))
import params as P0
_tx = W0.make_tx(_w, _w["address"], 10 ** 8, P0.tx_fee(10 ** 8), 1)
_raw = {k: v for k, v in _tx.items() if k != "sig"}
_foreign = dict(_tx, sig=ed.sign(bytes.fromhex(_w["secret"]), N.canon(_raw)).hex())
_bal = {_w["address"]: 10 ** 9}
check("FIZZY-signed tx valid", N.check_transfer(dict(_tx), dict(_bal), {}) is None)
check("tx signed without FIZZY domain rejected", N.check_transfer(_foreign, dict(_bal), {}) == "bad signature")
check("fee is exactly 2%: 1 FZY pays 0.02 FZY", P0.tx_fee(10 ** 8) == 2000000 and P0.tx_fee(123456789) == 2469136)
_low = W0.make_tx(_w, _w["address"], 10 ** 8, 10 ** 6, 1)          # 1% fee
check("1% fee rejected", "fee must be exactly 2%" in N.check_transfer(_low, dict(_bal), {}))
_high = W0.make_tx(_w, _w["address"], 10 ** 8, 3 * 10 ** 6, 1)      # 3% fee
check("3% fee rejected", "fee must be exactly 2%" in N.check_transfer(_high, dict(_bal), {}))
_dust = W0.make_tx(_w, _w["address"], 400000, P0.tx_fee(400000), 1)
check("payment below 0.005 FZY rejected", "below minimum" in N.check_transfer(_dust, dict(_bal), {}))
_min = W0.make_tx(_w, _w["address"], 500000, 10000, 1)
check("0.005 FZY with 0.0001 fee accepted", N.check_transfer(_min, dict(_bal), {}) is None)

# 1f. median-time-past: a block may not be dated at or before the median of the last 11 blocks
import params as PP
_c = N.Chain(None)
check("median-time-past of genesis = genesis time", _c.median_time_past() == PP.GENESIS_TIME)
_rl = N.RateLimiter(5)
check("rate limiter blocks floods, allows localhost",
      sum(_rl.ok("8.8.8.8") for _ in range(50)) <= 11 and all(_rl.ok("127.0.0.1") for _ in range(50)))

# 2. C hash vs Python reference
if not F.NATIVE:
    sys.exit("native library missing - run build first")
for i in range(3):
    h = os.urandom(80)
    check("hash vector %d: C == Python" % i, F.fizzy_hash(h) == F.hash_py(h))

# 3. Two-node network: relay, transfer, fork/reorg
DEV = W0.addr_from_pub(ed.public_key(b"\x07" * 32))
env = dict(os.environ, FIZZY_GENESIS_DIFF="20", FIZZY_DEV_ADDRESS=DEV, FIZZY_DEV_FEE_BP="200")
tmp = tempfile.mkdtemp()
procs = []


def start(port, peers=()):
    d = os.path.join(tmp, str(port))
    args = [sys.executable, "fizzy_node.py", "--datadir", d, "--port", str(port), "--no-seeds"]   # never the real network
    if peers:
        args += ["--peers"] + ["http://127.0.0.1:%d" % p for p in peers]
    procs.append(subprocess.Popen(args, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL))


def get(port, path):
    return json.loads(urllib.request.urlopen("http://127.0.0.1:%d%s" % (port, path), timeout=10).read())


def post(port, path, obj):
    req = urllib.request.Request("http://127.0.0.1:%d%s" % (port, path), json.dumps(obj).encode(),
                                 {"Content-Type": "application/json"})
    try:
        return json.loads(urllib.request.urlopen(req, timeout=20).read())
    except urllib.error.HTTPError as e:
        return json.loads(e.read())


def mine(port, addr, n):
    subprocess.run([sys.executable, "fizzy_miner.py", "--node", "http://127.0.0.1:%d" % port, "--address", addr, "--algo", "fizzy",
                    "--threads", "1", "--blocks", str(n)], env=env, stdout=subprocess.DEVNULL, timeout=120)


def wait(cond, secs=40):
    t = time.time()
    while time.time() - t < secs:
        try:
            if cond():
                return True
        except Exception:
            pass
        time.sleep(0.5)
    return False


try:
    import fizzy_wallet as W
    w1 = W.new_wallet(os.path.join(tmp, "w1.json"))
    w2 = W.new_wallet(os.path.join(tmp, "w2.json"))
    start(8661, [8662]); start(8662, [8661]); start(8663)
    time.sleep(2)
    mine(8661, w1["address"], 3)
    check("block relay: node B reaches height 3", wait(lambda: get(8662, "/info")["height"] == 3))
    tx = W.make_tx(w1, w2["address"], 5 * 10 ** 8, 10 ** 7, 1)      # 5 FZY + 2% = 0.1 FZY fee
    check("explorer page served", b"FIZZY Explorer" in urllib.request.urlopen("http://127.0.0.1:8661/", timeout=10).read())
    check("tx accepted by node A",post(8661, "/tx", tx).get("ok"))
    bad = dict(tx, amount=6 * 10 ** 8)
    check("tampered tx rejected", not post(8661, "/tx", bad).get("ok"))
    check("tx relayed to node B mempool", wait(lambda: len(get(8662, "/mempool")) == 1))
    mine(8662, w1["address"], 1)
    check("transfer confirmed on both nodes", wait(lambda: get(8661, "/balance/" + w2["address"])["balance"] == 5.0
                                                   and get(8662, "/balance/" + w2["address"])["balance"] == 5.0))
    # w1 mined 4 blocks (49 each after 2% dev share), sent 5 + 0.1 fee, and got the 0.1 fee back as miner of block 4
    check("miner paid 98% of 4 blocks + 2% tx fee, 5 sent",
          get(8661, "/balance/" + w1["address"])["balance_units"] == (4 * 49 - 5) * 10 ** 8)
    check("receiver got exactly 5 FZY", get(8661, "/balance/" + w2["address"])["balance_units"] == 5 * 10 ** 8)
    import params as P0
    DEV_REAL = P0.DEV_ADDRESS if P0.NETWORK == "mainnet" else DEV     # mainnet ignores test overrides (fee law)
    check("dev share 2% of 4 blocks = 4 FZY", abs(get(8661, "/balance/" + DEV_REAL)["balance"] - 4) < 1e-6)
    check("node reports dev fee 2%", get(8661, "/info")["dev_fee"] == 2.0)
    # a miner who strips the dev share out of the coinbase is rejected
    wk = get(8661, "/work?address=%s&algo=fizzy" % w1["address"])
    cb = dict(wk["txs"][0]); cb["amount"] += cb.pop("dev_amount"); cb.pop("dev_to")
    import fizzy_node as N2
    hdr = bytearray.fromhex(wk["header"]); hdr[36:68] = N2.merkle_of([cb] + wk["txs"][1:])
    hit = F.scan(bytes(hdr), 0, 2 ** 22, bytes.fromhex(wk["target"]))
    hdr[76:80] = hit[0].to_bytes(4, "little")
    r = post(8661, "/submit", dict(height=wk["height"], header=bytes(hdr).hex(), txs=[cb] + wk["txs"][1:]))
    check("block without dev share rejected", not r.get("ok") and "coinbase" in r.get("msg", ""))
    # fork: node C mined its own 1-block chain alone, then meets the heavier chain
    mine(8663, w2["address"], 1)
    check("node C has its own fork", get(8663, "/info")["tip"] != get(8661, "/info")["tip"])
    # offline signing: sign with no network, broadcast the file later
    acct = get(8661, "/balance/" + w1["address"])
    off = W.make_tx(w1, w2["address"], 10 ** 8, 2 * 10 ** 6, acct["pending_nonce"] + 1)
    check("offline-signed tx accepted when broadcast", post(8661, "/tx", off).get("ok"))
    big = urllib.request.Request("http://127.0.0.1:8661/tx", b"x" * (5 * 1024 * 1024), {"Content-Type": "application/json"})
    try:
        urllib.request.urlopen(big, timeout=20); check("oversized request refused (413)", False)
    except urllib.error.HTTPError as e:
        check("oversized request refused (413)", e.code == 413)
    except Exception:
        check("oversized request refused (413)", True)      # server closed the connection early: also refused
    post(8663, "/addpeer", {"peer": "http://127.0.0.1:8661"})
    check("node C reorgs to heavier chain",
          wait(lambda: get(8663, "/info")["tip"] == get(8661, "/info")["tip"] and get(8663, "/info")["height"] == 4))
    # ---- 2.1.1 a payment in a replaced block goes back in the queue and confirms on the new chain
    import fizzy_node as NR
    NR.P.GENESIS_DIFF = int(env["FIZZY_GENESIS_DIFF"])

    def mine_local(c, addr):
        k = c.template(addr)
        h = bytearray.fromhex(k["header"])
        h[76:80] = F.scan(bytes(h), 0, 2 ** 24, bytes.fromhex(k["target"]))[0].to_bytes(4, "little")
        return c.submit(dict(height=k["height"], header=bytes(h).hex(), txs=k["txs"]))[0]
    ra, rb = NR.Chain(None), NR.Chain(None)
    for _ in range(2):
        mine_local(ra, w1["address"])
    for b in ra.blocks[1:]:
        rb.submit(dict(b))
    ra.add_tx(W.make_tx(w1, w2["address"], 5 * 10 ** 8, 10 ** 7, 1))
    mine_local(ra, w1["address"])
    paid = ra.account(w2["address"])["balance"] == 5.0 and not ra.mempool
    for _ in range(3):
        mine_local(rb, w1["address"])
    check("2.1.1 lighter chain never replaces a heavier one", rb.replace(ra) is False)
    check("2.1.1 payment is back in the queue after a reorg", paid and ra.replace(rb) and len(ra.mempool) == 1)
    mine_local(ra, w1["address"])
    check("2.1.1 payment confirms again on the new chain, once",
          ra.account(w2["address"])["balance"] == 5.0 and not ra.mempool)
    # ---- 2.1 fast sync
    import fizzy_node as N3
    info = get(8661, "/info")
    hs = get(8661, "/hashes?from=0&count=5000")
    check("2.1 /hashes lists every block hash", len(hs) == info["height"] + 1 and hs[-1] == info["tip"])
    check("2.1 /tip matches /info", get(8661, "/tip") == {"height": info["height"], "hash": info["tip"]})
    blks = get(8661, "/blocks?from=1&count=500")
    check("2.1 /blocks serves batches above 100", len(blks) == info["height"])
    par, seq = N3.hash_blocks(blks), [N3._hash_of_block(b) for b in blks]
    check("2.1 parallel proof-of-work check == one by one", par == seq and all(par))
    N3.P.GENESIS_DIFF, N3.P.GENESIS_DIFF_RX = int(env["FIZZY_GENESIS_DIFF"]), int(env.get("FIZZY_GENESIS_DIFF_RX", N3.P.GENESIS_DIFF_RX))
    c = N3.Chain(None)
    n, err = c.submit_batch([dict(b) for b in blks])
    check("2.1 batch apply rebuilds the same chain", n == len(blks) and not err and c.tip["hash"] == info["tip"])
    badb = [dict(b) for b in blks]
    hb = bytearray.fromhex(badb[-1]["header"])
    for _x in range(1, 256):                      # v2.2: pick a nonce that really fails (diff 20 passes 1 time in 20)
        hb[76] ^= _x
        badb[-1]["header"] = bytes(hb).hex()
        if int.from_bytes(N3._hash_of_block(badb[-1]), "big") > N3.target_of(int(env["FIZZY_GENESIS_DIFF"])):
            break
        hb[76] ^= _x
    c2 = N3.Chain(None)
    n2, err2 = c2.submit_batch(badb)
    check("2.1 batch stops at a block with bad work", n2 == len(blks) - 1 and "work" in err2)
    # ---- 2.1 pool: shares checked, block found by a pool miner pays the pool wallet, PPLNS credit to the miner
    wp = W.new_wallet(os.path.join(tmp, "pool_wallet.json"))
    pool = subprocess.Popen([sys.executable, "fizzy_pool.py", "--node", "http://127.0.0.1:8661", "--host", "127.0.0.1",
                             "--port", "8664", "--wallet", os.path.join(tmp, "pool_wallet.json"),
                             "--datadir", os.path.join(tmp, "pool_data")], env=env, stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL)
    procs.append(pool)
    check("2.1 pool starts and follows the node", wait(lambda: get(8664, "/pool/tip")["height"] == get(8661, "/info")["height"]))
    h0 = get(8661, "/info")["height"]
    job = get(8664, "/pool/work?address=%s&algo=fizzy&worker=test&v=2.2.2" % w2["address"])
    check("2.1 pool job has share + block targets", job.get("job_id") and int(job["target"], 16) >= int(job["block_target"], 16))
    check("2.1 pool rejects an unknown job", not post(8664, "/pool/submit", dict(job_id="nope", nonce=1)).get("ok"))
    subprocess.run([sys.executable, "fizzy_miner.py", "--pool", "http://127.0.0.1:8664", "--address", w2["address"],
                    "--worker", "testpc", "--algo", "fizzy", "--threads", "1", "--blocks", "1", "--slice", "5"],
                   env=env, stdout=subprocess.DEVNULL, timeout=180)
    st = get(8664, "/pool/stats")
    check("2.1 pool found a block, node accepted it", st["stats"]["blocks"] >= 1 and get(8661, "/info")["height"] > h0)
    blk = get(8661, "/block/%d" % (h0 + 1))
    check("2.1 pool block pays the pool wallet (2% dev share kept)",
          blk["txs"][0]["to"] == wp["address"] and blk["txs"][0].get("dev_amount") == 10 ** 8)
    me = get(8664, "/pool/miner/" + w2["address"])
    check("2.1 PPLNS credit for the pool miner", me["pending"] > 0 and me["share_pct"] > 0)
    old = post(8664, "/pool/submit", dict(job_id=job["job_id"], nonce=0))
    check("2.1 share for an old block is stale", not old.get("ok"))
    # integrity check: a copy of the program with one changed file must fail
    import fizzy_verify as V
    if os.path.exists(V.MANIFEST):
        check("integrity check passes on release files", V.check(quiet=True))
        vt = tempfile.mkdtemp()
        for f in V.program_files() + ["MANIFEST.sha256"]:
            os.makedirs(os.path.dirname(os.path.join(vt, f)) or vt, exist_ok=True)
            shutil.copy2(f, os.path.join(vt, f))
        with open(os.path.join(vt, "params.py"), "a") as fh:
            fh.write("\n# tampered\n")
        r = subprocess.run([sys.executable, "fizzy_verify.py"], cwd=vt, capture_output=True, text=True)
        check("integrity check catches a changed file", r.returncode != 0 and "CHANGED  params.py" in r.stdout)
        shutil.rmtree(vt, ignore_errors=True)
finally:
    for p in procs:
        p.kill()
    shutil.rmtree(tmp, ignore_errors=True)

# ===== 2.2.0 security tests (no network needed) =====
import fizzy_node as SN
import fizzy_guard as SG
import params as SP

_sk = bytes(range(32))
_pub = ed.public_key(_sk)
_from = SN.addr_from_pub(_pub)
_tx = {"type": "transfer", "from": _from, "pubkey": _pub.hex(), "to": "FZY" + "1" * 40,
       "amount": SP.COIN, "fee": SP.tx_fee(SP.COIN), "nonce": 1}
_tx["sig"] = ed.sign(_sk, SN.tx_sign_bytes(_tx)).hex()
check("2.2 wallet-made payment is standard", SN.tx_is_standard(_tx))
_pad = dict(_tx, sig=_tx["sig"] + " " * 2000)
check("2.2 padded signature still verifies (old hole)", SN.check_transfer(dict(_pad), {_from: 10 * SP.COIN}, {}) is None)
check("2.2 padded signature is refused by policy", not SN.tx_is_standard(_pad))
check("2.2 upper-case hex refused by policy", not SN.tx_is_standard(dict(_tx, sig=_tx["sig"].upper())))
_c = SN.Chain(None)
_c.bal[_from] = 10 * SP.COIN
_ok, _msg = _c.add_tx(_pad)
check("2.2 node will not take a padded payment", not _ok and "non-standard" in _msg)
_calls = [0]
_real_verify = SN.ed.verify
def _count(*a):
    _calls[0] += 1
    return _real_verify(*a)
SN.ed.verify = _count
SN._SIG_OK.clear()
for _ in range(5):
    SN.check_transfer(dict(_tx), {_from: 10 * SP.COIN}, {})
SN.ed.verify = _real_verify
check("2.2 signature cache: 5 checks, 1 real verify", _calls[0] == 1)
_bad = dict(_tx, to="FZY" + "2" * 40)
check("2.2 cache never accepts a changed payment", SN.check_transfer(_bad, {_from: 10 * SP.COIN}, {}) == "bad signature")

# checkpoints
_g = SN.Chain(None)
_save_cp = SP.CHECKPOINTS
SP.CHECKPOINTS = {1: "00" * 32}
_t = _g.template("FZY" + "3" * 40)
_v = _g._validate(dict(height=1, header=_t["header"], txs=_t["txs"]), time.time(), prehash=b"\0" * 31 + b"\1")
SP.CHECKPOINTS = _save_cp
check("2.2 block that breaks a checkpoint is refused", not _v[0] and "checkpoint" in _v[1])
if SP.NETWORK == "mainnet":
    check("2.2 mainnet has checkpoints at 100 and 120", set(SP.CHECKPOINTS) >= {100, 120})

# reorg depth limit
class _FakeChain:
    def height(self): return 200
_save_fp = SN.fork_point
SN.fork_point = lambda c, p: 100
SN.BANNED.clear()
check("2.2 100-block reorg refused (limit %d)" % SP.MAX_REORG, SN.full_replay(_FakeChain(), "http://203.0.113.9:8645") is False)
check("2.2 peer that tried it is banned", SN.is_banned("http://203.0.113.9:8645"))
SN.fork_point = _save_fp
SN.BANNED.clear()
check("2.2 bad-block errors ban, stale ones do not",
      SN._bad_block_error("insufficient work") and SN._bad_block_error("checkpoint mismatch at height 5")
      and not SN._bad_block_error("stale: prev mismatch") and not SN._bad_block_error(""))

# peer addresses from strangers
check("2.2 LAN / loopback / router peers refused",
      not any(SG.public_url(u) for u in ("http://127.0.0.1:8645", "http://192.168.1.1:80", "http://10.0.0.5:8645",
                                         "http://169.254.169.254", "http://[::1]:8645", "http://0.0.0.0:8645",
                                         "http://100.64.0.1:8645")))
check("2.2 public peer address allowed", SG.public_url("http://8.8.8.8:8645"))

# browser protection
class _Hd(dict):
    def get(self, k, d=None):
        return dict.get(self, k.lower(), d)
class _Req:
    def __init__(self, ip, **h):
        self.client_address = (ip, 5000)
        self.headers = _Hd({k.lower().replace("_", "-"): v for k, v in h.items()})
_J = "application/json"
check("2.2 HQ's own page can send commands", SG.local_request(_Req("127.0.0.1", Host="127.0.0.1:8650",
      Origin="http://127.0.0.1:8650", Content_Type=_J, Sec_Fetch_Site="same-origin"), 8650, True))
check("2.2 script on this PC can send commands", SG.local_request(_Req("127.0.0.1", Host="127.0.0.1:8650", Content_Type=_J), 8650, True))
check("2.2 other web site refused", not SG.local_request(_Req("127.0.0.1", Host="127.0.0.1:8650",
      Origin="https://evil.example", Content_Type=_J), 8650, True))
check("2.2 DNS rebinding refused", not SG.local_request(_Req("127.0.0.1", Host="evil.example:8650", Content_Type=_J), 8650, True))
check("2.2 another local page (node explorer) refused", not SG.local_request(_Req("127.0.0.1", Host="127.0.0.1:8650",
      Origin="http://127.0.0.1:8645", Content_Type=_J), 8650, True))
check("2.2 text/plain form post refused", not SG.local_request(_Req("127.0.0.1", Host="127.0.0.1:8650",
      Content_Type="text/plain"), 8650, True))
check("2.2 cross-site fetch refused", not SG.local_request(_Req("127.0.0.1", Host="127.0.0.1:8650",
      Content_Type=_J, Sec_Fetch_Site="cross-site"), 8650, True))
check("2.2 other computer refused", not SG.local_request(_Req("203.0.113.5", Host="127.0.0.1:8650", Content_Type=_J), 8650, True))

# pool: fake share flood + unlock lockout
import fizzy_pool as SPool
_pl = SPool.Pool.__new__(SPool.Pool)
_pl.lock = threading.RLock() if "threading" in globals() else __import__("threading").RLock()
_pl.bad, _pl.blocked, _pl.stats = {}, {}, {"blocked": 0}
for _ in range(SPool.BAD_SHARES):
    _pl._fake_share("203.0.113.7")
check("2.2 pool blocks a fake-share flooder", _pl.is_blocked("203.0.113.7"))
check("2.2 pool leaves honest miners alone", not _pl.is_blocked("203.0.113.8"))
_wt = tempfile.mkdtemp()
_wpath = os.path.join(_wt, "w.json")
W0.new_wallet(_wpath, "correct horse battery")
_pl.wallet_path, _pl.unlock_fails, _pl.unlock_until, _pl.wallet, _pl.payout_note = _wpath, 0, 0.0, None, ""
for _ in range(SPool.UNLOCK_TRIES):
    _pl.unlock("wrong")
_r = _pl.unlock("correct horse battery")
check("2.2 pool unlock locks after %d wrong passwords" % SPool.UNLOCK_TRIES, not _r[0] and "too many" in _r[1])
_pl.unlock_until = 0
check("2.2 right password works after the lock", _pl.unlock("correct horse battery")[0])
shutil.rmtree(_wt, ignore_errors=True)

# 2.2.2 upgrade sign: version comes only from the official servers; sign shows when older, goes when upgraded
import threading as _th
from http.server import BaseHTTPRequestHandler as _BH, HTTPServer as _HS
import fizzy_notice as FN
_srvver = {"v": "2.2.3"}


class _VH(_BH):
    def log_message(self, *a):
        pass

    def do_GET(self):
        b = json.dumps({"version": _srvver["v"]}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)


_vs = _HS(("127.0.0.1", 0), _VH)
_th.Thread(target=_vs.serve_forever, daemon=True).start()
_vu = ["http://127.0.0.1:%d/info" % _vs.server_address[1], "http://127.0.0.1:1/info"]   # 2nd one is offline
check("2.2.2 version compare", FN.is_older("2.2.1", "2.2.2") and not FN.is_older("2.2.2", "2.2.2")
      and not FN.is_older("2.2.10", "2.2.9") and FN.vtuple("junk") == (0,) and FN.vtuple("2.2.0") == FN.vtuple("2.2"))
_n = FN.Notice(version="2.2.2", urls=_vu).check()
check("2.2.2 older copy shows the upgrade sign", _n["outdated"] and _n["latest"] == "2.2.3"
      and "UPGRADE TO v2.2.3 LATEST" in _n["message"])
check("2.2.2 upgraded copy: sign gone", not FN.Notice(version="2.2.3", urls=_vu).check()["outdated"])
check("2.2.2 newer than official: no sign", not FN.Notice(version="2.3.0", urls=_vu).check()["outdated"])
_srvver["v"] = "<b>99</b>"
check("2.2.2 junk version from server ignored", not FN.Notice(version="2.2.2", urls=_vu).check()["outdated"])
check("2.2.2 no official servers reachable: no sign", not FN.Notice(version="1.0", urls=["http://127.0.0.1:1/info"]).check()["outdated"])
check("2.2.2 testnet has no official servers", FN.official_urls() == [] if P0.NETWORK != "mainnet" else True)
_vs.shutdown()
for _f in ("fizzy_hq.html", "fizzy_minedash.html", "explorer.html", "fizzy_pool.html"):
    check("2.2.2 sign script in " + _f, "function fzyUpgrade(" in open(_f, encoding="utf-8").read())
check("2.2.2 HQ has the all miners & nodes cell", 'id="flRows"' in open("fizzy_hq.html", encoding="utf-8").read())

# release check: invalid signature and planted code must fail
import fizzy_verify as SV
if os.path.exists(SV.MANIFEST):
    _vt = tempfile.mkdtemp()
    for f in SV.program_files() + ["MANIFEST.sha256"]:
        os.makedirs(os.path.dirname(os.path.join(_vt, f)) or _vt, exist_ok=True)
        shutil.copy2(f, os.path.join(_vt, f))
    _ws = os.path.join(_vt, "wallet.json")
    W0.new_wallet(_ws)
    _wl = W0.load_wallet(_ws)
    _m = b"FIZZY release manifest v1\0" + open(os.path.join(_vt, "MANIFEST.sha256"), "rb").read()
    json.dump({"address": _wl["address"], "pubkey": _wl["pubkey"],
               "sig": ed.sign(bytes.fromhex(_wl["secret"]), _m).hex()}, open(os.path.join(_vt, "MANIFEST.sig"), "w"))
    _r = subprocess.run([sys.executable, "fizzy_verify.py"], cwd=_vt, capture_output=True, text=True)
    check("2.2 non-official signer gets a warning", _r.returncode == 0 and "NOT the official" in _r.stdout)
    with open(os.path.join(_vt, "MANIFEST.sha256"), "a") as fh:
        fh.write("\n")
    _r = subprocess.run([sys.executable, "fizzy_verify.py"], cwd=_vt, capture_output=True, text=True)
    check("2.2 invalid signature now FAILS the check", _r.returncode != 0 and "INVALID" in _r.stdout)
    _m = b"FIZZY release manifest v1\0" + open(os.path.join(_vt, "MANIFEST.sha256"), "rb").read()
    json.dump({"address": _wl["address"], "pubkey": _wl["pubkey"],
               "sig": ed.sign(bytes.fromhex(_wl["secret"]), _m).hex()}, open(os.path.join(_vt, "MANIFEST.sig"), "w"))
    open(os.path.join(_vt, "json.py"), "w").write("print('PLANTED CODE RAN')\n")
    _r = subprocess.run([sys.executable, "-I", os.path.join(_vt, "fizzy_verify.py")], cwd=_vt, capture_output=True, text=True)
    check("2.2 planted json.py is caught (and never runs)", _r.returncode != 0 and "EXTRA    json.py" in _r.stdout
          and "PLANTED" not in _r.stdout)
    shutil.rmtree(_vt, ignore_errors=True)

print("ALL OK" if ok else "FAILED")
sys.exit(0 if ok else 1)
