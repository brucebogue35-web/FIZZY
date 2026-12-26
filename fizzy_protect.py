"""FIZZY 2.2.2 protection: the same chain protections as SHAME COIN and CRIM COIN. Node policy, not chain rules.

1. Genesis lock      - a mainnet node refuses to start if its genesis block is not the official FIZZY genesis
                       (the genesis holds the developer address and the 2% / 2% fee law).
2. Tamper-proof load - every saved block is fully re-checked at start-up, proof of work included. An edited
                       block is caught, the good blocks are kept and the rest is repaired from the backup.
3. Live file guard   - every 10 minutes the node compares chain.jsonl with its own checked copy in memory.
                       If the file was changed by anything else, the changed file is kept aside and rewritten.
4. Checkpoints       - every 1200th block becomes a local checkpoint once it is MAX_REORG blocks deep.
                       A chain that disagrees with one is refused, whatever work it claims.
5. Auto backups      - <your user folder>/FIZZY_BACKUPS (outside the FIZZY folder):
                         mainnet_<genesis>/chain_latest.jsonl.gz     refreshed every 10 minutes
                         mainnet_<genesis>/chain_YYYYMMDD.jsonl.gz   one per day, newest 14 kept
                         mainnet_<genesis>/auto_checkpoints_latest.json
                         pool/pool_state_latest.json + one per day   (never restored automatically: could pay twice)
                       A shorter chain never overwrites a longer backup.
"""
import glob
import gzip
import json
import os
import shutil
import time

import params as P

DAYS_KEPT = 14


def default_dir():
    return os.environ.get("FIZZY_BACKUP_DIR") or os.path.join(os.path.expanduser("~"), "FIZZY_BACKUPS")


def check_genesis(genesis_hash):
    """Mainnet: refuse to run a copy whose genesis (developer address, fee law, launch settings) was changed.
    Test runs that deliberately change the genesis difficulty (FIZZY_GENESIS_DIFF) are on their own test chain."""
    if P.NETWORK != "mainnet" or not getattr(P, "MAINNET_GENESIS_HASH", ""):
        return
    if os.environ.get("FIZZY_GENESIS_DIFF") or os.environ.get("FIZZY_GENESIS_DIFF_RX"):
        return
    if genesis_hash != P.MAINNET_GENESIS_HASH:
        raise SystemExit("FIZZY GENESIS LOCK: this copy's genesis block (%s...) is not the official FIZZY genesis "
                         "(%s...). The developer address, fee law and launch settings are locked. "
                         "Download an official copy of FIZZY." % (genesis_hash[:16], P.MAINNET_GENESIS_HASH[:16]))


def _keep_newest(pattern):
    for old in sorted(glob.glob(pattern))[:-DAYS_KEPT]:
        try:
            os.remove(old)
        except OSError:
            pass


def _write_json(path, obj):
    with open(path + ".tmp", "w") as f:
        json.dump(obj, f, indent=1)
    os.replace(path + ".tmp", path)


class Protector:
    def __init__(self, chain, root, hasher, log=None):
        self.chain, self.hasher = chain, hasher
        self.log = log or (lambda m: print(m, flush=True))
        self.root = root
        self.dir = os.path.join(root, "%s_%s" % (P.NETWORK, chain.blocks[0]["hash"][:8]))
        self.latest = os.path.join(self.dir, "chain_latest.jsonl.gz")
        self.saved_tip, self.saved_at = None, None
        self.file_repairs, self.restored = 0, 0
        self.warned_short = False
        d = os.path.dirname(os.path.abspath(chain.path)) if chain.path else ""
        self.pool_state = os.path.join(os.path.dirname(d), "pool_data", "pool_state.json") if d else ""

    # ------------------------------------------------------------------ restore
    def _read(self, path):
        """Blocks in one backup file, stopping quietly at the first damaged part."""
        out = []
        try:
            with gzip.open(path, "rt", encoding="utf-8") as f:
                for line in f:
                    if line.strip():
                        b = json.loads(line)
                        if not isinstance(b, dict):
                            break
                        out.append(b)
        except (OSError, EOFError, ValueError):
            pass
        return out

    def restore(self):
        """Take back blocks this node lost (file missing, cut short or edited) from the backups.
        Only a backup that CONTAINS our whole chain is used, and every restored block is fully re-checked."""
        c = self.chain
        files = [self.latest] + sorted(glob.glob(os.path.join(self.dir, "chain_2*.jsonl.gz")), reverse=True)
        before = c.height()
        for path in files:
            if not os.path.isfile(path):
                continue
            blks = self._read(path)
            with c.lock:
                h = c.height()
                if len(blks) <= h:
                    continue
                if any(blks[i - 1].get("hash") != c.blocks[i]["hash"] for i in range(1, h + 1)):
                    continue                                    # backup is on another branch: not used
                extra = [dict(b) for b in blks[h:]]
            for i in range(0, len(extra), 256):
                part = extra[i:i + 256]
                k, err = c.submit_batch(part, self.hasher(part))
                if err or k < len(part):
                    if err:
                        self.log("[protect] backup %s stops being valid at block %d: %s"
                                 % (os.path.basename(path), c.height() + 1, err))
                    break
        gained = c.height() - before
        if gained > 0:
            self.restored += gained
            self.log("[protect] restored %d block(s) from your backup; height is now %d" % (gained, c.height()))
        return gained

    # ------------------------------------------------------------------ live file guard
    def guard_file(self):
        """chain.jsonl must be exactly the checked chain in memory. Anything else changed it: repair it."""
        c = self.chain
        if not c.path:
            return True
        with c.lock:
            want = [json.dumps(b) for b in c.blocks[1:]]
            try:
                with open(c.path) as f:
                    have = [ln.rstrip("\n") for ln in f if ln.strip()]
            except OSError:
                have = None
            if have == want:
                return True
            if have is not None:
                try:
                    os.replace(c.path, c.path + ".changed-%d" % int(time.time()))
                except OSError:
                    pass
            with open(c.path + ".tmp", "w") as f:
                f.write("".join(x + "\n" for x in want))
            os.replace(c.path + ".tmp", c.path)
        self.file_repairs += 1
        self.log("[protect] WARNING: chain.jsonl was %s outside FIZZY - rewritten from the checked chain in memory"
                 % ("deleted" if have is None else "changed"))
        return False

    # ------------------------------------------------------------------ save
    def save(self):
        """Back up the checked blocks in memory (never the file on disk)."""
        c = self.chain
        with c.lock:
            tip = c.tip["hash"]
            lines = [json.dumps(b) + "\n" for b in c.blocks[1:]]
        if not lines or tip == self.saved_tip:
            return False
        meta = os.path.join(self.dir, "height.txt")
        try:
            with open(meta) as f:
                saved_height = int(f.read())
        except (OSError, ValueError):
            saved_height = 0
        if len(lines) < saved_height - P.MAX_REORG:           # never replace a longer backup with a shorter chain
            if not self.warned_short:
                self.log("[protect] your chain (%d) is much shorter than the backup (%d): backup NOT overwritten"
                         % (len(lines), saved_height))
                self.warned_short = True
            return False
        os.makedirs(self.dir, exist_ok=True)
        with gzip.open(self.latest + ".tmp", "wt", encoding="utf-8") as f:
            f.write("".join(lines))
        os.replace(self.latest + ".tmp", self.latest)
        shutil.copyfile(self.latest, os.path.join(self.dir, "chain_%s.jsonl.gz" % time.strftime("%Y%m%d")))
        _keep_newest(os.path.join(self.dir, "chain_2*.jsonl.gz"))
        with open(meta + ".tmp", "w") as f:
            f.write(str(len(lines)))
        os.replace(meta + ".tmp", meta)
        if c.auto_path and os.path.isfile(c.auto_path):
            try:
                shutil.copyfile(c.auto_path, os.path.join(self.dir, "auto_checkpoints_latest.json"))
            except OSError:
                pass
        self.saved_tip, self.saved_at = tip, time.time()
        return True

    def save_pool(self):
        """Copy the pool's balances. Never restored automatically: an old copy could pay miners twice."""
        if not self.pool_state or not os.path.isfile(self.pool_state):
            return False
        d = os.path.join(self.root, "pool")
        os.makedirs(d, exist_ok=True)
        for name in ("pool_state_latest.json", "pool_state_%s.json" % time.strftime("%Y%m%d")):
            shutil.copyfile(self.pool_state, os.path.join(d, name))
        _keep_newest(os.path.join(d, "pool_state_2*.json"))
        return True

    def run_once(self):
        for job in (self.guard_file, self.save, self.save_pool):
            try:
                job()
            except Exception as e:
                self.log("[protect] %s failed (will try again): %s" % (job.__name__, e))

    # ------------------------------------------------------------------ report
    def audit(self):
        c = self.chain
        with c.lock:
            height = c.height()
            hashes = [b["hash"] for b in c.blocks]
            auto = dict(c.auto)
        official_ok = all(hashes[h] == v for h, v in P.CHECKPOINTS.items() if h <= height)
        auto_ok = all(h <= height and hashes[h] == v for h, v in auto.items())
        genesis_ok = (P.NETWORK != "mainnet" or not getattr(P, "MAINNET_GENESIS_HASH", "")
                      or hashes[0] == P.MAINNET_GENESIS_HASH)
        try:
            with open(os.path.join(self.dir, "height.txt")) as f:
                backup_height = int(f.read())
        except (OSError, ValueError):
            backup_height = 0
        try:
            age = int(time.time() - os.path.getmtime(self.latest))
        except OSError:
            age = None
        every, deep = P.AUTO_CHECKPOINT_EVERY, P.MAX_REORG
        nxt = ((max(0, height - deep) // every) + 1) * every
        return dict(genesis_ok=genesis_ok, official_checkpoints=len(P.CHECKPOINTS), official_checkpoints_ok=official_ok,
                    checkpoint_every=every, local_checkpoints=len(auto), local_checkpoints_ok=auto_ok,
                    last_checkpoint_height=max(auto) if auto else 0, next_checkpoint_height=nxt,
                    next_checkpoint_noted_at=nxt + deep, max_reorg=deep,
                    backup_dir=self.dir, backup_height=backup_height, backup_age_seconds=age,
                    backup_ok=backup_height >= height - 20 and age is not None and age < 3 * P.BACKUP_EVERY + 60,
                    file_repairs=self.file_repairs, restored_blocks=self.restored,
                    ok=bool(genesis_ok and official_ok and auto_ok))


def report(port=None):
    """PROTECTION.bat: ask the running node on this PC for its protection report and print it plainly."""
    import urllib.request
    port = port or P.RPC_PORT
    try:
        with urllib.request.urlopen("http://127.0.0.1:%d/protection" % port, timeout=10) as r:
            a = json.loads(r.read())
    except Exception as e:
        print("Could not reach the FIZZY node on this PC (port %d): %s" % (port, e))
        print("Start the node first, then run this again.")
        return False
    if a.get("backups") == "off":
        print("Backups are OFF on this node (started with --no-backup).")
        return False
    yn = lambda v: "OK" if v else "PROBLEM"
    print("FIZZY protection report")
    print("  Genesis lock          : %s" % yn(a["genesis_ok"]))
    print("  Official checkpoints  : %s (%d)" % (yn(a["official_checkpoints_ok"]), a["official_checkpoints"]))
    print("  Local checkpoints     : %s (%d, every %d blocks; next is block %d, noted at height %d)"
          % (yn(a["local_checkpoints_ok"]), a["local_checkpoints"], a["checkpoint_every"],
             a["next_checkpoint_height"], a["next_checkpoint_noted_at"]))
    print("  Deepest reorg allowed : %d blocks" % a["max_reorg"])
    age = a["backup_age_seconds"]
    print("  Backup                : %s (height %d, %s) in %s" % (yn(a["backup_ok"]), a["backup_height"],
          "never saved" if age is None else "%d min old" % (age // 60), a["backup_dir"]))
    print("  Chain file repaired   : %d time(s) since start; blocks restored from backup: %d"
          % (a["file_repairs"], a["restored_blocks"]))
    print("RESULT: %s" % ("ALL PROTECTED" if a["ok"] and a["backup_ok"] else "CHECK THE LINES ABOVE"))
    return True


if __name__ == "__main__":
    report()
