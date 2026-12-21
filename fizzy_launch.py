"""FIZZY mainnet launch. Run ONCE, on launch day, via LAUNCH.bat.

What it does, in order:
  1. runs the full self-test (stops if anything fails)
  2. keeps your old test wallet as wallet_testnet_OLD.json and makes a NEW password-protected wallet.json
     (this is your developer + mining address on mainnet)
  3. asks your seed node's public IP and a genesis headline (dev fee is fixed at 2%)
  4. stamps the genesis block with the current time and writes everything into params.py
  5. moves the test chain aside (fizzy_data_testnet_OLD_...), nothing is deleted
  6. rebuilds the integrity manifest and signs it with your new wallet
  7. builds the public release ZIP (no wallets, no chain, no personal files) + its SHA-256
After this, FIZZY mainnet exists. Changing params.py afterwards would split the network.
"""
import argparse
import getpass
import hashlib
import ipaddress
import json
import os
import re
import shutil
import subprocess
import sys
import time
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
os.chdir(HERE)
sys.path.insert(0, HERE)
from fizzy_version import VERSION   # release number lives in fizzy_version.py

RELEASE_SKIP_DIRS = {"__pycache__", "LAUNCH_DOCS", "FIZZY_release"}
RELEASE_SKIP_PREFIX = ("wallet", "fizzy_data", "signed_tx", "launch_record", "node.log", "tuned.json", "node.txt",
                       "peers.txt", "lib", "params_testnet_backup")


def ask(prompt, default=""):
    v = input("%s%s: " % (prompt, " [%s]" % default if default else "")).strip()
    return v or default


def valid_host(h):
    try:
        ip = ipaddress.ip_address(h)
        return not (ip.is_private or ip.is_loopback or ip.is_unspecified)
    except ValueError:
        return bool(re.fullmatch(r"[A-Za-z0-9.-]{3,253}", h)) and "." in h


def write_launch_block(network, gtime, msg, dev, fee_bp, seeds):
    p = open("params.py").read()
    block = ("# ===== LAUNCH BLOCK (written by fizzy_launch.py) =====\n"
             "NETWORK = %r\nGENESIS_TIME = %d\nGENESIS_MSG = %r\nDEV_ADDRESS = %r\nDEV_FEE_BP = %d\nSEEDS = %r\n"
             "# ===== END LAUNCH BLOCK =====" % (network, gtime, msg, dev, fee_bp, seeds))
    new, n = re.subn(r"# ===== LAUNCH BLOCK.*?# ===== END LAUNCH BLOCK =====", lambda m: block, p, flags=re.S)
    if n != 1:
        sys.exit("params.py launch block not found - is this the v13 package?")
    shutil.copy2("params.py", "params_testnet_backup.py")
    with open("params.py", "w", newline="\n") as f:
        f.write(new)


def build_release(out_dir):
    os.makedirs(out_dir, exist_ok=True)
    name = os.path.join(out_dir, "FIZZY-%s-mainnet.zip" % VERSION)
    with zipfile.ZipFile(name, "w", zipfile.ZIP_DEFLATED) as z:
        for root, dirs, files in os.walk(HERE):
            dirs[:] = [d for d in dirs if d not in RELEASE_SKIP_DIRS and not d.startswith(("fizzy_data", "."))]
            for f in files:
                if f.startswith(RELEASE_SKIP_PREFIX) or f.endswith((".so", ".pyc", ".tmp")):
                    continue
                full = os.path.join(root, f)
                z.write(full, os.path.join("FIZZY-%s" % VERSION, os.path.relpath(full, HERE)))
    sha = hashlib.sha256(open(name, "rb").read()).hexdigest()
    open(name + ".sha256.txt", "w").write("%s  %s\n" % (sha, os.path.basename(name)))
    return name, sha


class _Keep(dict):
    def __missing__(self, k):
        return "{" + k + "}"


def fill_docs(values, out_dir, also_root_readme=False):
    """Fill LAUNCH_DOCS templates with the real launch values."""
    d = os.path.join(HERE, "LAUNCH_DOCS")
    for name in ("ANN_BitcoinTalk.txt", "README.md", "RELEASE_NOTES.md"):
        src = os.path.join(d, name)
        if os.path.exists(src):
            text = open(src, encoding="utf-8").read().format_map(_Keep(values))
            open(os.path.join(out_dir, name), "w", encoding="utf-8", newline="\n").write(text)
            if also_root_readme and name == "README.md":
                open(os.path.join(HERE, name), "w", encoding="utf-8", newline="\n").write(text)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--yes", action="store_true", help=argparse.SUPPRESS)        # automated test only
    ap.add_argument("--fee", default=None)
    ap.add_argument("--seed", default=None)
    ap.add_argument("--headline", default=None)
    ap.add_argument("--skip-test", action="store_true", help=argparse.SUPPRESS)
    a = ap.parse_args()

    import params as P
    if P.NETWORK == "mainnet":
        sys.exit("FIZZY mainnet is already launched (params.py says mainnet). Nothing to do.")

    print(__doc__)
    if not a.yes and ask("Type LAUNCH to start FIZZY mainnet") != "LAUNCH":
        sys.exit("Cancelled. Nothing was changed.")

    # 1. self-test
    if not a.skip_test:
        print("\n[1/7] Running the self-test...")
        if subprocess.run([sys.executable, "test_all.py"]).returncode != 0:
            sys.exit("Self-test FAILED. Launch stopped, nothing was changed.")

    # 3 (asked first so nothing changes if an answer is bad)
    print("\n[2/7] Launch settings")
    fee_bp = P.LAW_DEV_FEE_BP            # developer fee: law, exactly 2% of each block subsidy
    print("  Developer fee: 2% of each block reward.  Transaction fee: 2% of each payment (to the miner).")
    print("  Find your public IP by searching 'what is my ip' in a browser on this PC.")
    seed = a.seed if a.seed is not None else ask("Your seed node public IP or hostname (Enter = no seed yet)", "")
    seeds = []
    if seed:
        host, _, port = seed.replace("http://", "").rstrip("/").partition(":")
        if not valid_host(host):
            sys.exit("'%s' is not a public IP or hostname (192.168.x.x and 10.x.x.x are home addresses, not public)" % host)
        seeds = ["http://%s:%s" % (host, port or P.RPC_PORT)]
    headline = a.headline if a.headline is not None else ask("Genesis headline (any short text, like Bitcoin's newspaper line)",
                                                              "FIZZY mainnet launch")
    headline = headline[:120]

    # 2. new wallet
    print("\n[3/7] Your new mainnet wallet (developer fee and mining rewards go here)")
    import fizzy_wallet as W
    if os.path.exists("wallet.json"):
        old = "wallet_testnet_OLD.json"
        if os.path.exists(old):
            old = "wallet_testnet_OLD_%d.json" % int(time.time())
        os.replace("wallet.json", old)
        print("  Old test wallet kept as", old)
    pw = os.environ.get("FIZZY_LAUNCH_PASSWORD") if a.yes else None
    if not pw:
        pw = W.ask_new_password()
    w = W.new_wallet("wallet.json", pw)
    print("  Mainnet address:", w["address"])

    # 4. genesis
    gtime = int(time.time()) - 60
    gmsg = "%s %s" % (time.strftime("%Y-%m-%d", time.gmtime(gtime)), headline)
    write_launch_block("mainnet", gtime, gmsg, w["address"], fee_bp, seeds)
    print("\n[4/7] Genesis stamped: %s UTC, %r" % (time.strftime("%Y-%m-%d %H:%M", time.gmtime(gtime)), gmsg))

    # 5. move test chain aside
    stamp = time.strftime("%Y%m%d_%H%M%S")
    if os.path.isdir("fizzy_data"):
        os.replace("fizzy_data", "fizzy_data_testnet_OLD_%s" % stamp)
        print("[5/7] Test chain moved to fizzy_data_testnet_OLD_%s" % stamp)
    for f in ("peers.txt",):
        if os.path.exists(f):
            os.replace(f, f + ".testnet_OLD")

    # genesis hash, in a fresh process so the new params are used
    g = subprocess.run([sys.executable, "-c", "import fizzy_node as N;g=N.make_genesis();print(g['hash'])"],
                       capture_output=True, text=True).stdout.strip()

    vals = dict(dev_fee=("%g" % (fee_bp / 100)), dev_address=w["address"] if fee_bp else "none",
                launch_utc=time.strftime("%Y-%m-%d %H:%M", time.gmtime(gtime)),
                launch_date=time.strftime("%d %b %Y", time.gmtime(gtime)), genesis_msg=gmsg, genesis_hash=g,
                seed=seeds[0] if seeds else "none yet", github_url="GITHUB_LINK_HERE", version=VERSION,
                release_zip="FIZZY-%s-mainnet.zip" % VERSION,
                release_sha256="see FIZZY-%s-mainnet.zip.sha256.txt next to the download" % VERSION)
    os.makedirs(os.path.join(HERE, "FIZZY_release"), exist_ok=True)
    fill_docs(vals, os.path.join(HERE, "FIZZY_release"), also_root_readme=True)

    # 6. manifest + signature
    print("[6/7] Integrity manifest and release signature")
    import fizzy_verify as V
    V.make()
    import fizzy_ed25519 as ed
    full = W.load_wallet("wallet.json", pw)
    msg = b"FIZZY release manifest v1\0" + open(V.MANIFEST, "rb").read()
    json.dump({"address": full["address"], "pubkey": full["pubkey"],
               "sig": ed.sign(bytes.fromhex(full["secret"]), msg).hex()}, open(V.SIGFILE, "w"), indent=1)
    full["secret"] = None

    # 7. release
    print("[7/7] Building the public release ZIP")
    zpath, sha = build_release(os.path.join(HERE, "FIZZY_release"))
    rec = dict(launched_utc=time.strftime("%Y-%m-%d %H:%M:%S", time.gmtime(gtime)), genesis_hash=g, genesis_msg=gmsg,
               dev_address=w["address"] if fee_bp else "", dev_fee_percent=fee_bp / 100, seeds=seeds,
               release_zip=os.path.basename(zpath), release_sha256=sha, signer=w["address"], version=VERSION)
    json.dump(rec, open("launch_record.json", "w"), indent=1)
    vals["release_sha256"] = sha
    fill_docs(vals, os.path.join(HERE, "FIZZY_release"))      # GitHub/forum copies get the real SHA-256

    print("\n================ FIZZY MAINNET IS LAUNCHED ================")
    for k, v in rec.items():
        print("  %-16s %s" % (k, v))
    print("""
NEXT (see LAUNCH_DOCS\\LAUNCH_CHECKLIST.txt):
  1. Back up wallet.json to a USB stick NOW, and remember the password.
  2. Start SEEDNODE.bat and leave it running (router port 8645 must be forwarded to this PC).
  3. Start mining in FIZZY HQ (START FIZZY.bat) so block 1 appears.
  4. Upload FIZZY_release\\%s to GitHub Releases.
  5. FIZZY_release has README.md, RELEASE_NOTES.md and ANN_BitcoinTalk.txt already filled in.
     Add your GitHub link to the ANN post, then post it.
""" % os.path.basename(zpath))


if __name__ == "__main__":
    main()
