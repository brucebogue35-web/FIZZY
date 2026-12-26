"""FIZZY 2.2.2 protection self-test. Works on a COPY of your mainnet chain (never touches the real one).
   python test_protect.py   (needs SETUP.bat done and at least 205 blocks; uses port 18645-18646)"""
import gzip, json, os, shutil, subprocess, sys, tempfile, time, urllib.request
HERE = os.path.dirname(os.path.abspath(__file__))
LIVE = sys.argv[1] if len(sys.argv) > 1 else os.path.join(HERE, "fizzy_data", "chain.jsonl")
sys.path.insert(0, HERE); os.chdir(HERE)
import params as P, fizzy_node as N, fizzy_protect as PR
ok = True
def check(name, cond):
    global ok; print("%-66s %s" % (name, "OK" if cond else "FAILED")); ok &= bool(cond)
quiet = lambda m: None
def fresh():
    d = tempfile.mkdtemp(); os.makedirs(d + "/fizzy_data"); shutil.copy(LIVE, d + "/fizzy_data/chain.jsonl"); return d
lines = open(LIVE).read().splitlines()
NB = len(lines)

# 1 genesis lock + real chain
check("official genesis matches the pinned hash", N.make_genesis()["hash"] == P.MAINNET_GENESIS_HASH)
d = fresh(); c = N.Chain(d + "/fizzy_data")
check("real chain loads fully (%d blocks, all PoW re-checked)" % len(lines), c.height() == NB >= 205)
check("new official checkpoint 150 is on the real chain", c.blocks[150]["hash"] == P.CHECKPOINTS[150])
bk = tempfile.mkdtemp(); pr = PR.Protector(c, bk, N.hash_blocks, quiet)
check("first backup saved", pr.save() and os.path.isfile(pr.latest))
check("backup holds all %d blocks" % NB, len(pr._read(pr.latest)) == NB)
check("audit says all OK", pr.audit()["ok"] and pr.audit()["backup_ok"])

# 2 edited header, hash left as it was (2.2.1 trusted the saved hash)
blk = json.loads(lines[99]); hdr = bytearray.fromhex(blk["header"]); hdr[40] ^= 1; blk["header"] = hdr.hex()
ed = lines[:99] + [json.dumps(blk)] + lines[100:]
d2 = fresh(); open(d2 + "/fizzy_data/chain.jsonl", "w").write("\n".join(ed) + "\n")
c2 = N.Chain(d2 + "/fizzy_data")
check("edited block 100 caught at load (kept 99 good blocks)", c2.height() == 99)
check("edited file kept aside as .damaged", any(".damaged-" in f for f in os.listdir(d2 + "/fizzy_data")))
p2 = PR.Protector(c2, bk, N.hash_blocks, quiet)
check("restore from backup brings it back to %d" % NB, p2.restore() == NB - 99 and c2.height() == NB)
check("repaired chain.jsonl == original", open(d2 + "/fizzy_data/chain.jsonl").read().splitlines() == lines)

# 3 edited payment (amount changed)
blk = json.loads(lines[49]); blk["txs"][0]["amount"] += 1
d3 = fresh(); open(d3 + "/fizzy_data/chain.jsonl", "w").write("\n".join(lines[:49] + [json.dumps(blk)] + lines[50:]) + "\n")
c3 = N.Chain(d3 + "/fizzy_data"); PR.Protector(c3, bk, N.hash_blocks, quiet).restore()
check("edited coinbase amount caught + repaired from backup", c3.height() == NB and c3.blocks[50]["hash"] == json.loads(lines[49])["hash"])

# 4 chain file deleted / cut short
d4 = fresh(); os.remove(d4 + "/fizzy_data/chain.jsonl"); c4 = N.Chain(d4 + "/fizzy_data")
PR.Protector(c4, bk, N.hash_blocks, quiet).restore()
check("deleted chain.jsonl fully restored from backup", c4.height() == NB)
d5 = fresh(); open(d5 + "/fizzy_data/chain.jsonl", "w").write("\n".join(lines[:120]) + "\n"); c5 = N.Chain(d5 + "/fizzy_data")
PR.Protector(c5, bk, N.hash_blocks, quiet).restore()
check("cut-short chain.jsonl restored from backup", c5.height() == NB)

# 5 backup on another branch is never used; shorter chain never overwrites backup
p5 = PR.Protector(N.Chain(None), bk, N.hash_blocks, quiet); p5.dir = pr.dir; p5.latest = pr.latest
c6 = N.Chain(None)
for b in lines[:30]: c6._add(json.loads(b), time.time() + 1e9, persist=False)
p6 = PR.Protector(c6, bk, N.hash_blocks, quiet)
check("30-block chain does NOT overwrite the %d-block backup" % NB, p6.save() is False and len(p6._read(p6.latest)) == NB)

# 6 live file guard
d7 = fresh(); c7 = N.Chain(d7 + "/fizzy_data"); p7 = PR.Protector(c7, tempfile.mkdtemp(), N.hash_blocks, quiet)
check("guard: untouched file passes", p7.guard_file() is True)
t = open(c7.path).read().replace('"amount": 4900000000', '"amount": 9900000000', 1); open(c7.path, "w").write(t)
check("guard: file edited while running is caught and rewritten", p7.guard_file() is False and
      open(c7.path).read().splitlines() == lines and any(".changed-" in f for f in os.listdir(d7 + "/fizzy_data")))
os.remove(c7.path)
check("guard: file deleted while running is rewritten", p7.guard_file() is False and os.path.isfile(c7.path))

# 7 local checkpoints (interval shrunk to 25 for the test; real value 1200)
check("real setting: checkpoint every 1200 blocks", P.AUTO_CHECKPOINT_EVERY == 1200)
P.AUTO_CHECKPOINT_EVERY = 25
d8 = fresh(); c8 = N.Chain(d8 + "/fizzy_data")
check("local checkpoints noted only once %d deep (25..150)" % P.MAX_REORG, sorted(c8.auto) == list(range(25, NB - P.MAX_REORG + 1, 25)))
saved = json.load(open(d8 + "/fizzy_data/auto_checkpoints.json"))
check("auto_checkpoints.json written with genesis", saved["genesis"] == P.MAINNET_GENESIS_HASH and len(saved["points"]) == len(range(25, NB - P.MAX_REORG + 1, 25)))
fake = N.Chain(None); fake.blocks = [dict(b) for b in c8.blocks]; fake.blocks[100] = dict(fake.blocks[100], hash="ab" * 32)
fake.work = c8.work + 10 ** 12
check("heavier chain that conflicts with a local checkpoint is refused", c8.replace(fake) is False and c8.height() == NB)
d9 = fresh(); os.makedirs(d9 + "/fizzy_data", exist_ok=True)
json.dump(dict(genesis=P.MAINNET_GENESIS_HASH, every=25, points={"50": "00" * 32}), open(d9 + "/fizzy_data/auto_checkpoints.json", "w"))
c9 = N.Chain(d9 + "/fizzy_data")
check("chain file disagreeing with a local checkpoint stops loading there", c9.height() == 49)
pp = PR.Protector(c8, tempfile.mkdtemp(), N.hash_blocks, quiet); pp.save()
check("auto checkpoints copied into the backup", os.path.isfile(os.path.join(pp.dir, "auto_checkpoints_latest.json")))
P.AUTO_CHECKPOINT_EVERY = 1200

# 8 pool balances backed up, never restored
d10 = fresh(); os.makedirs(d10 + "/pool_data"); json.dump({"x": 1}, open(d10 + "/pool_data/pool_state.json", "w"))
c10 = N.Chain(d10 + "/fizzy_data"); r10 = tempfile.mkdtemp(); p10 = PR.Protector(c10, r10, N.hash_blocks, quiet)
check("pool balances backed up", p10.save_pool() and os.path.isfile(r10 + "/pool/pool_state_latest.json"))

# 9 the real node program, end to end
def run_node(folder, extra, env=None):
    return subprocess.Popen([sys.executable, os.path.join(folder, "fizzy_node.py"), "--datadir", d11 + "/fizzy_data",
                             "--port", "18645", "--no-seeds"] + extra, cwd=folder, env=env,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
d11 = fresh(); r11 = tempfile.mkdtemp()
pnode = run_node(HERE, ["--backup-dir", r11])
a = None
for _ in range(60):
    time.sleep(0.5)
    try:
        a = json.loads(urllib.request.urlopen("http://127.0.0.1:18645/protection", timeout=3).read()); break
    except Exception: pass
check("node starts on the real chain and reports protection", a is not None and a["ok"] and a["genesis_ok"])
time.sleep(1)
check("node made its first backup right away", a is not None and os.path.isfile(os.path.join(r11, "mainnet_e3c01719", "chain_latest.jsonl.gz")))
info = json.loads(urllib.request.urlopen("http://127.0.0.1:18645/info", timeout=3).read())
check("node height %d, same genesis" % NB, info["height"] == NB and info["genesis"] == P.MAINNET_GENESIS_HASH)
try:
    req = urllib.request.Request("http://127.0.0.1:18645/protection", headers={"Origin": "http://evil.example"})
    urllib.request.urlopen(req, timeout=3); check("report refuses web pages", False)
except urllib.error.HTTPError as e:
    check("report refuses web pages (403)", e.code == 403)
r = subprocess.run([sys.executable, "fizzy_protect.py"], cwd=HERE, capture_output=True, text=True,
                   env=dict(os.environ, PYTHONPATH=HERE))
pnode.terminate(); out = pnode.communicate(timeout=10)[0]
check("startup line shows protection", "Protection: genesis LOCKED" in out)

# 10 genesis lock: a copy with the developer address changed refuses to start
gx = tempfile.mkdtemp(); shutil.copytree(HERE, gx + "/f", ignore=shutil.ignore_patterns("fizzy_data", "__pycache__"))
pp_ = gx + "/f/params.py"; s = open(pp_).read()
open(pp_, "w").write(s.replace("FZY6057dc595a7f6084976269c7b8cc3a5349859de7", "FZY0000000000000000000000000000000000000000"))
pr2 = subprocess.run([sys.executable, "fizzy_node.py", "--datadir", gx + "/dd", "--port", "18646", "--no-seeds"],
                     cwd=gx + "/f", capture_output=True, text=True, timeout=60)
check("copy with changed dev address refuses to start (genesis lock)", pr2.returncode != 0 and "GENESIS LOCK" in (pr2.stdout + pr2.stderr))
open(pp_, "w").write(s.replace("GENESIS_MSG = '2026-12-20 FIZZHASH'", "GENESIS_MSG = 'other'"))
pr3 = subprocess.run([sys.executable, "fizzy_node.py", "--datadir", gx + "/dd", "--port", "18646", "--no-seeds"],
                     cwd=gx + "/f", capture_output=True, text=True, timeout=60)
check("copy with changed launch settings refuses to start", pr3.returncode != 0 and "GENESIS LOCK" in (pr3.stdout + pr3.stderr))
print("ALL PROTECTION TESTS PASSED" if ok else "SOME TESTS FAILED"); sys.exit(0 if ok else 1)
