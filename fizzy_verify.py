"""FIZZY integrity check: makes sure no program file (scripts, DLLs, pages) has been changed or swapped.

  python fizzy_verify.py            check every file against MANIFEST.sha256
  python fizzy_verify.py --make     write a new MANIFEST.sha256 (after YOU change files on purpose)
  python fizzy_verify.py --sign     sign the manifest with your wallet (proves the release came from you)

The signature check prints the signer's address. Compare it with your own published address:
anyone can sign a manifest, only YOUR address proves it was you.
"""
import json
import os
import sys

import fizzy_crypto as C

HERE = os.path.dirname(os.path.abspath(__file__))
MANIFEST = os.path.join(HERE, "MANIFEST.sha256")
SIGFILE = os.path.join(HERE, "MANIFEST.sig")
EXTS = (".py", ".c", ".cpp", ".sh", ".dll", ".so", ".html", ".bat", ".txt", ".md")
SKIP = {"MANIFEST.sha256", "MANIFEST.sig", "peers.txt", "node.txt", "node.log", "pool.txt", "mine_pool.txt"}


def program_files():
    out = []
    for root, dirs, files in os.walk(HERE):
        dirs[:] = [d for d in dirs if d not in ("__pycache__", "LAUNCH_DOCS", "FIZZY_release", "pool_data")
                   and not d.startswith((".", "fizzy_data"))]
        for f in files:
            rel = os.path.relpath(os.path.join(root, f), HERE).replace("\\", "/")
            if f.endswith(EXTS) and f not in SKIP and not f.startswith(("wallet", "signed_tx", "params_testnet_backup", "launch_record")):
                out.append(rel)
    return sorted(out)


def make():
    lines = ["%s  %s" % (C.sha256_file(os.path.join(HERE, f)), f) for f in program_files()]
    open(MANIFEST, "w", newline="\n").write("\n".join(lines) + "\n")
    if os.path.exists(SIGFILE):
        os.remove(SIGFILE)       # old signature no longer matches
    print("MANIFEST.sha256 written: %d files" % len(lines))


def check(quiet=False):
    if not os.path.exists(MANIFEST):
        print("No MANIFEST.sha256 found - cannot check files.")
        return False
    bad = []
    for line in open(MANIFEST):
        if not line.strip():
            continue
        h, f = line.strip().split("  ", 1)
        p = os.path.join(HERE, f)
        if not os.path.exists(p):
            if f.endswith((".so", ".dll")):
                continue         # built locally by SETUP.bat
            bad.append("MISSING  " + f)
        elif C.sha256_file(p) != h:
            bad.append("CHANGED  " + f)
    sig = signer()
    if bad:
        print("INTEGRITY CHECK FAILED - these files are not the released versions:")
        for b in bad:
            print("  " + b)
        return False
    if not quiet:
        print("Integrity check OK: all program files match MANIFEST.sha256")
        print("Signed by: %s" % sig if sig else "Manifest is not signed (python fizzy_verify.py --sign to sign it)")
    return True


def signer():
    """Address that signed the manifest, None if unsigned, raises if the signature is bad."""
    if not os.path.exists(SIGFILE):
        return None
    import fizzy_ed25519 as ed
    from fizzy_node import addr_from_pub
    s = json.load(open(SIGFILE))
    msg = b"FIZZY release manifest v1\0" + open(MANIFEST, "rb").read()
    pub = bytes.fromhex(s["pubkey"])
    if not ed.verify(pub, msg, bytes.fromhex(s["sig"])) or addr_from_pub(pub) != s["address"]:
        print("WARNING: MANIFEST.sig is INVALID - the manifest was changed after signing")
        return "INVALID SIGNATURE"
    return s["address"]


def find_wallet():
    """wallet.json next to this script, else --wallet PATH, else ask for it."""
    if "--wallet" in sys.argv:
        return sys.argv[sys.argv.index("--wallet") + 1].strip('"')
    p = os.path.join(HERE, "wallet.json")
    if os.path.exists(p):
        return p
    print("No wallet.json in this folder.")
    print("Drag your DEV wallet.json (the one in your live FIZZY folder) into this window, then press Enter:")
    return input("> ").strip().strip('"')


def sign():
    import fizzy_ed25519 as ed
    import fizzy_wallet as W
    path = find_wallet()
    if not os.path.isfile(path):
        print("Wallet not found:", path)
        sys.exit(1)
    w = W.load_wallet(path)
    msg = b"FIZZY release manifest v1\0" + open(MANIFEST, "rb").read()
    sig = ed.sign(bytes.fromhex(w["secret"]), msg)
    json.dump({"address": w["address"], "pubkey": w["pubkey"], "sig": sig.hex()}, open(SIGFILE, "w"), indent=1)
    print("Manifest signed by", w["address"])


if __name__ == "__main__":
    if "--make" in sys.argv:
        make()
    elif "--sign" in sys.argv:
        sign()
    else:
        sys.exit(0 if check() else 1)
