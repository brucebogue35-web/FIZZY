# FIZZY (FZY)

A CPU-only proof-of-work cryptocurrency with two independent mining algorithms: **RandomX (rx/0)** and **FIZZYHASH**.

| | |
|---|---|
| Algorithms | RandomX rx/0 + FIZZYHASH, separate difficulty each |
| Block target | 20 min per algorithm (~10 min overall) |
| Reward / halving | 50 FZY, halving every 420,000 blocks |
| Max supply | ~42,000,000 FZY |
| Premine | None |
| Developer fee | 2% of block subsidy, consensus-enforced, to `FZY6057dc595a7f6084976269c7b8cc3a5349859de7` |
| Transaction fee | Exactly 2% of the amount sent (rounded up), paid to the miner; smallest payment 0.005 FZY |
| Fee law | Both 2% fees are part of the genesis block: change them and you are on a different chain |
| Signatures | Ed25519, mainnet-bound |
| Wallet encryption | ChaCha20-Poly1305 + scrypt |
| Node port | 8645 |
| Mining threads | Standard: all CPU threads minus 2 (e.g. 16-thread CPU mines with 14) |

**Mainnet launched:** 2026-12-20 09:30 UTC
**Genesis hash:** `e3c0171998eff48f1d529bd2d70d6e3fc7c4c27ebdb511229f83b66ab14c1b66`
**Genesis message:** 2026-12-20 FIZZHASH

## Quick start (Windows 10/11)

1. Install Python 3.12 from python.org (tick *Add python.exe to PATH*).
2. Download `FIZZY-1.0.4-mainnet.zip` from Releases and check its SHA-256: `see FIZZY-1.0.4-mainnet.zip.sha256.txt next to the download`
3. Unzip, run `SETUP.bat` once.
4. Run `START FIZZY.bat`. It makes a password-protected wallet and opens the FIZZY HQ dashboard.
5. Press **Start mining**.

## Verify your download

`VERIFY.bat` checks every program file against `MANIFEST.sha256` and shows who signed it.
Genuine releases from 1.0.4 on are signed by `FZYe3881b72f7d8de5023518f16eb5d0f1ac69aeaeb` (1.0.0 to 1.0.3 were signed by `FZY6057dc595a7f6084976269c7b8cc3a5349859de7`).

## Run a public node

Forward TCP 8645 to your PC, run `FIREWALL.bat` once, then `SEEDNODE.bat`.

## Files

| File | Purpose |
|---|---|
| `fizzy_node.py` | Full node: consensus, P2P sync, HTTP API, explorer |
| `fizzy_miner.py` | Multi-threaded CPU miner |
| `fizzy_wallet.py` | Wallet: send, receive, encryption, backup, offline signing |
| `fizzy_hq.py` / `fizzy_hq.html` | FIZZY HQ dashboard |
| `fizzyhash.c`, `rx_source/` | Source of the hashing libraries |
| `fizzy_crypto.py`, `fizzy_ed25519.py` | ChaCha20-Poly1305 and Ed25519, pure Python |
| `fizzy_verify.py` | Release integrity check |
| `test_all.py` | Full self-test |

Seed node: `http://118.82.235.248:8645`
