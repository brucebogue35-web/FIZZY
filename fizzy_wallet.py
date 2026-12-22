"""FIZZY wallet v2: Ed25519 key, address, balance, signed sends, offline (cold) signing.

Encryption: ChaCha20-Poly1305 + scrypt (N=2^17). New wallets are password protected by default.
Older wallets (plain, or the v1 password format) still open, and `encrypt` upgrades them to v2.
Back up wallet.json AND remember the password. Without the password the coins cannot be recovered.
"""
import argparse
import getpass
import hashlib
import hmac
import json
import os
import sys
import time
import urllib.request

import fizzy_crypto as C
import fizzy_ed25519 as ed
import params as P
from fizzy_node import addr_from_pub, tx_sign_bytes, valid_address

MIN_PASSWORD = 10


# ---------- v1 format (read only, kept so old wallets still open) ----------
def _v1_keystream(key, nonce, n):
    out, i = b"", 0
    while len(out) < n:
        out += hashlib.sha256(key + nonce + i.to_bytes(4, "big")).digest()
        i += 1
    return out[:n]


def _v1_decrypt(enc, password):
    salt, nonce, ct = bytes.fromhex(enc["salt"]), bytes.fromhex(enc["nonce"]), bytes.fromhex(enc["ct"])
    key = hashlib.scrypt(password.encode(), salt=salt, n=2 ** 15, r=8, p=1, dklen=64, maxmem=2 ** 27)
    if not hmac.compare_digest(hmac.new(key[32:], nonce + ct, hashlib.sha256).digest(), bytes.fromhex(enc["mac"])):
        raise ValueError("wrong password")
    return bytes(a ^ b for a, b in zip(ct, _v1_keystream(key[:32], nonce, len(ct))))


# ---------- v2 ----------
def encrypt_secret(secret, password):
    return C.seal(secret, password)


def decrypt_secret(enc, password):
    if enc.get("v") == 2:
        return C.unseal(enc, password)
    return _v1_decrypt(enc, password)


def _write_atomic(path, obj):
    """Write to a temp file then swap it in, so a crash never leaves a half-written wallet."""
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        json.dump(obj, f, indent=1)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


def _check_pub(w, secret):
    if ed.public_key(secret).hex() != w["pubkey"]:
        raise ValueError("wallet file is damaged: key does not match address")


def new_wallet(path, password=None):
    if os.path.exists(path):
        sys.exit("%s already exists, not overwriting" % path)
    secret = os.urandom(32)
    pub = ed.public_key(secret)
    w = {"pubkey": pub.hex(), "address": addr_from_pub(pub), "created": int(time.time())}
    if password:
        w["enc"] = encrypt_secret(secret, password)
    else:
        w["secret"] = secret.hex()
    _write_atomic(path, w)
    return w


def is_encrypted(path):
    return "enc" in json.load(open(path))


def encryption_level(w):
    if "enc" not in w:
        return "NONE (plain secret key on disk)"
    return "v2 ChaCha20-Poly1305 + scrypt" if w["enc"].get("v") == 2 else "v1 (old, run 'encrypt' to upgrade)"


def load_wallet(path, password=None):
    """Returns a dict with 'secret' filled in (asks for the password if the wallet is encrypted)."""
    w = json.load(open(path))
    if "enc" in w:
        if password is None:
            password = getpass.getpass("Wallet password: ")
        w["secret"] = decrypt_secret(w["enc"], password).hex()
    _check_pub(w, bytes.fromhex(w["secret"]))
    return w


def set_password(path, new_password, old_password=None):
    """Encrypt a plain wallet, upgrade a v1 wallet to v2, or change the password. Returns the new file dict."""
    w = load_wallet(path, old_password)
    secret = bytes.fromhex(w.pop("secret"))
    w.pop("enc", None)
    w["enc"] = encrypt_secret(secret, new_password)
    _write_atomic(path, w)
    return w


def backup(path, dest_dir="."):
    """Copy the (already encrypted) wallet to a dated backup file. Refuses to back up a plain wallet."""
    w = json.load(open(path))
    if "enc" not in w or w["enc"].get("v") != 2:
        raise ValueError("encrypt the wallet first (menu option 5), then back it up")
    name = os.path.join(dest_dir, "wallet_backup_%s.json" % time.strftime("%Y%m%d_%H%M%S"))
    _write_atomic(name, w)
    return name


def make_tx(w, to, amount_units, fee_units, nonce):
    tx = {"type": "transfer", "from": w["address"], "pubkey": w["pubkey"], "to": to,
          "amount": amount_units, "fee": fee_units, "nonce": nonce}
    tx["sig"] = ed.sign(bytes.fromhex(w["secret"]), tx_sign_bytes(tx)).hex()
    return tx


def call(url, data=None):
    req = urllib.request.Request(url, data=json.dumps(data).encode() if data is not None else None,
                                 headers={"Content-Type": "application/json"})
    try:
        return json.loads(urllib.request.urlopen(req, timeout=15).read())
    except urllib.error.HTTPError as e:
        return json.loads(e.read())


def fmt(units):
    return ("%d.%08d" % divmod(units, P.COIN)).rstrip("0").rstrip(".")


def parse_amount(text):
    """FZY amount text -> units, exact (no floating point). Refuses more than 8 decimals or below the minimum."""
    from decimal import Decimal, InvalidOperation
    try:
        d = Decimal(text.strip())
    except InvalidOperation:
        sys.exit("bad amount")
    units = d * P.COIN
    if units != units.to_integral_value() or units < P.MIN_AMOUNT:
        sys.exit("amount must be at least 0.005 FZY with at most 8 decimals")
    return int(units)


def ask_new_password():
    pw = getpass.getpass("New password (at least %d characters): " % MIN_PASSWORD)
    if len(pw) < MIN_PASSWORD:
        sys.exit("password too short")
    if pw != getpass.getpass("Repeat password: "):
        sys.exit("passwords differ")
    return pw


def main():
    ap = argparse.ArgumentParser(description="FIZZY wallet v2")
    ap.add_argument("cmd", choices=["new", "address", "status", "balance", "send", "encrypt", "passwd", "backup",
                                    "sign", "broadcast"])
    ap.add_argument("args", nargs="*", help="send/sign: TO_ADDRESS AMOUNT   broadcast: FILE")
    ap.add_argument("--wallet", default="wallet.json")
    ap.add_argument("--node", default="http://127.0.0.1:%d" % P.RPC_PORT)
    ap.add_argument("--yes", action="store_true", help="send without asking to confirm")
    ap.add_argument("--plain", action="store_true", help="with 'new': no password (not recommended)")
    ap.add_argument("--encrypt", action="store_true", help=argparse.SUPPRESS)   # old flag, now the default
    ap.add_argument("--nonce", type=int, default=0, help="with 'sign': the account nonce to use (offline)")
    ap.add_argument("--out", default="", help="with 'sign': file for the signed transaction")
    a = ap.parse_args()
    from fizzy_node import check_law
    check_law()

    if a.cmd == "new":
        pw = None
        if not a.plain:
            if not sys.stdin.isatty():
                sys.exit("run this in a console window so it can ask for a password (or add --plain)")
            pw = ask_new_password()
        w = new_wallet(a.wallet, pw)
        print("Created %s. Address: %s" % (a.wallet, w["address"]))
        if pw:
            print("Encrypted with ChaCha20-Poly1305. Do not lose the password: it cannot be recovered.")
    elif a.cmd == "address":
        print(json.load(open(a.wallet))["address"])
    elif a.cmd == "status":
        w = json.load(open(a.wallet))
        print("Address:    %s\nEncryption: %s" % (w["address"], encryption_level(w)))
    elif a.cmd in ("encrypt", "passwd"):
        w = json.load(open(a.wallet))
        old = None
        if "enc" in w:
            old = getpass.getpass("Current password: ")
            try:
                decrypt_secret(w["enc"], old)
            except ValueError:
                sys.exit("wrong password")
        pw = ask_new_password()
        set_password(a.wallet, pw, old)
        print("Wallet encrypted (v2 ChaCha20-Poly1305 + scrypt). Do not lose the password: it cannot be recovered.")
        print("Now make a backup (menu option 6) and keep it somewhere other than this computer.")
    elif a.cmd == "backup":
        try:
            print("Encrypted backup written to", backup(a.wallet))
        except ValueError as e:
            sys.exit(str(e))
    elif a.cmd == "balance":
        addr = json.load(open(a.wallet))["address"]
        r = call("%s/balance/%s" % (a.node, addr))
        print("%s: %s %s (nonce %d)" % (addr, r["balance"], P.TICKER, r["nonce"]))
    elif a.cmd in ("send", "sign"):
        if len(a.args) != 2 or not valid_address(a.args[0]):
            sys.exit("usage: fizzy_wallet.py %s TO_ADDRESS AMOUNT" % a.cmd)
        try:
            w = load_wallet(a.wallet)
        except ValueError as e:
            sys.exit(str(e))
        if a.cmd == "sign":     # offline / cold signing: no network used at all
            if a.nonce < 1:
                sys.exit("offline signing needs --nonce N (your current nonce + 1, see 'balance' on an online computer)")
            amt = parse_amount(a.args[1])
            tx = make_tx(w, a.args[0], amt, P.tx_fee(amt), a.nonce)
            out = a.out or "signed_tx_%d.json" % a.nonce
            json.dump(tx, open(out, "w"), indent=1)
            print("Signed offline. Copy %s to an online computer and run: fizzy_wallet.py broadcast %s" % (out, out))
            return
        amt = parse_amount(a.args[1])
        fee = P.tx_fee(amt)
        print("Sending %s FZY to %s\nFee (2%%):  %s FZY\nTotal:     %s FZY" % (fmt(amt), a.args[0], fmt(fee), fmt(amt + fee)))
        if not a.yes and input("Type Y to send: ").strip().lower() != "y":
            sys.exit("Cancelled, nothing sent.")
        acct = call("%s/balance/%s" % (a.node, w["address"]))
        tx = make_tx(w, a.args[0], amt, fee, acct["pending_nonce"] + 1)
        r = call(a.node + "/tx", tx)
        print("sent, txid %s (confirms in the next block)" % r["msg"] if r.get("ok") else "rejected: %s" % r.get("msg"))
    elif a.cmd == "broadcast":
        if len(a.args) != 1:
            sys.exit("usage: fizzy_wallet.py broadcast FILE")
        r = call(a.node + "/tx", json.load(open(a.args[0])))
        print("sent, txid %s" % r["msg"] if r.get("ok") else "rejected: %s" % r.get("msg"))


if __name__ == "__main__":
    main()
