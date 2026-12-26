<p align="center"><img src="../assets/fizzy-emblem.svg" alt="Official FIZZY emblem" width="260"></p>

# FIZZY (FZY)

A CPU-only proof-of-work cryptocurrency with two independent mining algorithms: **RandomX (rx/0)** and **FIZZYHASH**.

**Current release: 2.2.2** - chain protection: genesis lock, tamper-proof blocks, checkpoints every 1200 blocks, automatic backups and a program-file lock. Includes 2.2.1 (admin dashboard, pool payment fix) and the 2.2.0 security update: checkpoints and a reorg limit against 51% attacks, chain-bloat and DoS fixes, browser protection for HQ, the node and the pool, and a stricter VERIFY.bat.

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
| Official pool | `http://fizzycoin-cpu.ddns.net:8655` |
| Pool port | 8655 (`POOL.bat`) |
| Mining threads | Standard: all CPU threads minus 2 (e.g. 16-thread CPU mines with 14) |

**Mainnet launched:** 2026-12-20 09:30 UTC
**Genesis hash:** `e3c0171998eff48f1d529bd2d70d6e3fc7c4c27ebdb511229f83b66ab14c1b66`
**Genesis message:** 2026-12-20 FIZZHASH

## Quick start (Windows 10/11)

1. Install Python 3.12 from python.org (tick *Add python.exe to PATH*).
2. Download `FIZZY-2.2.2-mainnet.zip` from Releases and check its SHA-256 (see `FIZZY-2.2.2-mainnet.zip.sha256.txt` next to the download).
3. Unzip, run `SETUP.bat` once.
4. Run `START FIZZY.bat`. It makes a password-protected wallet and opens the FIZZY HQ dashboard.
5. Choose **Solo** or **Pool** (an empty pool box = the official pool), then press **Start**.

Website: https://brucebogue35-web.github.io/fizzy/

## Verify your download

`VERIFY.bat` checks every program file against `MANIFEST.sha256` and shows who signed it.
Genuine releases from 1.0.4 on (including 2.2.2) are signed by `FZYe3881b72f7d8de5023518f16eb5d0f1ac69aeaeb` (1.0.0 to 1.0.3 were signed by `FZY6057dc595a7f6084976269c7b8cc3a5349859de7`).

## Run a public node

Forward TCP 8645 to your PC, run `FIREWALL.bat` once, then `SEEDNODE.bat`.

## Mine on the official pool

Official FIZZY pool: **`http://fizzycoin-cpu.ddns.net:8655`**

In FIZZY HQ press **Pool** and **Start** (an empty pool box means the official pool), or paste another pool address and press **Save**.
Or run `MINE.bat` and press Enter for the official pool (S = solo). The pool's web page (open the pool address in a browser)
shows your hashrate, balance and payouts.

## Run a pool

Forward TCP 8655 (and 8645) to your PC and run `FIREWALL.bat` once. Then either tick **Host my pool** in FIZZY HQ
(the pool then starts and stops with `START FIZZY.bat`; type your wallet password in the Pool panel and press **Unlock**
so it can pay miners), or run `POOL.bat` on its own.

Tick **Auto-start mining** too, and one double-click on `START FIZZY.bat` starts the node, the pool and the miner together.
A watchdog in HQ restarts any of them that stops.

| | |
|---|---|
| Payout scheme | PPLNS: a found block is shared over the last 2 x block-difficulty of shares, by share weight |
| Confirmations | 10 blocks before credits can be paid (orphaned pool blocks pay nothing) |
| Payouts | Automatic from 1 FZY (`--payout`), checked every minute; the network's 2% tx fee comes out of each payout |
| Pool fee | 0% by default (`--fee`) |
| Share difficulty | Per computer, aims for one share every ~15 s; every share is checked with the real hash |
| Stale work | Pool and miners check the chain tip every second and switch to new work at once |

## Chain protection (2.2.2)

| | |
|---|---|
| Genesis lock | A mainnet node refuses to start unless its genesis is `e3c01719...` (it holds the dev address and the 2% / 2% fee law) |
| Tamper-proof blocks | Every saved block is fully re-checked at start-up, proof of work included; an edited `chain.jsonl` is caught and repaired |
| File guard | Every 10 minutes the node checks `chain.jsonl` against its checked chain in memory and rewrites it if anything changed it |
| Checkpoints | Official: blocks 100, 120, 150. Local: every 1200th block once 50 blocks deep. Reorgs deeper than 50 blocks are refused |
| Auto backups | `<user folder>\FIZZY_BACKUPS`: chain every 10 min, daily copies kept 14 days, checkpoints and pool balances. Lost or edited blocks are restored automatically (pool balances never are) |
| File lock | `lock\LOCK_FIZZY.bat` blocks changes to program files; `UNLOCK_FIZZY.bat` before updating or signing |
| Report | `PROTECTION.bat` (node running) shows all of the above |

## Upgrade sign and admin view (2.2.2)
- Every FIZZY program (node, pool, miner, FIZZY HQ, miner dashboard, explorer, pool page) checks the official FIZZY
  servers every 10 minutes. If your copy is older than the version they run, a big **UPGRADE TO vX LATEST VERSION OF
  FIZZYCOIN** sign shows on every dashboard and in every console window. Upgrade and it goes away by itself.
  Only the official servers count, so nobody else can put up a fake sign.
- Miners older than 2.2.2 don't have the sign built in, so the official pool sends them the message about once every
  10 minutes (their window shows it as a "pool error" line, they wait 5 seconds and keep mining). Anyone who looks up
  their address on the pool page also sees the sign if one of their computers is out of date.
- FIZZY HQ (the owner's admin page) has one **All miners & nodes** cell: every connected node, every pool miner and
  every solo miner on your node, each with its version and an "upgrade" flag.

## Faster syncing (2.1)

Blocks download 500 at a time and the next batch downloads while the current one is checked. Proof-of-work is checked
on several CPU threads at once (all threads minus 2, up to 12), each batch is written to disk in one go, and a reorg
finds its fork point with one request. Older 1.0.x nodes still sync with 2.1 nodes in both directions.

## Files

| File | Purpose |
|---|---|
| `fizzy_node.py` | Full node: consensus, P2P sync, HTTP API, explorer |
| `fizzy_miner.py` | Multi-threaded CPU miner (solo or pool) |
| `fizzy_pool.py` / `fizzy_pool.html` | Mining pool server and its public web page |
| `fizzy_wallet.py` | Wallet: send, receive, encryption, backup, offline signing |
| `fizzy_hq.py` / `fizzy_hq.html` | FIZZY HQ dashboard |
| `fizzyhash.c`, `rx_source/` | Source of the hashing libraries |
| `fizzy_crypto.py`, `fizzy_ed25519.py` | ChaCha20-Poly1305 and Ed25519, pure Python |
| `fizzy_verify.py` | Release integrity check |
| `fizzy_protect.py` | Genesis lock, backups, file guard, protection report |
| `lock/` | Program-file lock (`LOCK_FIZZY.bat`, `UNLOCK_FIZZY.bat`) |
| `test_all.py` | Full self-test |
| `test_protect.py` | Protection self-test (uses your own chain) |

Seed node: `http://fizzycoin-cpu.ddns.net:8645` (backup `http://118.82.143.142:8645`)  
Official pool: `http://fizzycoin-cpu.ddns.net:8655`
