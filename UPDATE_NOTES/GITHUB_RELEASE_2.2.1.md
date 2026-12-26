# FIZZY 2.2.1: admin dashboard and pool payment fix

**Please update.** Includes everything in the 2.2.0 security release. If you run a pool, update now.

**Website:** https://brucebogue35-web.github.io/fizzy/
**Official pool:** `http://fizzycoin-cpu.ddns.net:8655`
**Seed node:** `http://fizzycoin-cpu.ddns.net:8645`

- **Pool payment fix:** each payout is recorded the moment it is sent. Before, a pool restarted within about 5 seconds of a payout could pay that miner twice.
- **New FIZZY HQ dashboard:** one scrolling page with a menu that stays at the top.
  - Warnings: node or pool down, payouts locked, no new blocks, changed files, address not working.
  - Pool admin: every miner with hashrate, owed and paid, plus pool blocks, payments and blocked computers.
  - Network: measured hashrate per algorithm, difficulty, block times and who is finding blocks.
  - Wallets, nodes, explorer, security, logs and official links.
- **Restart pool** button in FIZZY HQ.
- The peer count now includes nodes that connect to you.
- Pool admin details are only visible on the PC running the pool.

Consensus, genesis, the 2% dev fee and the 2% transaction fee are **unchanged**. 2.2.1 works alongside older nodes.

**Upgrading:** close FIZZY, unzip into a new folder, copy your `wallet.json`, `fizzy_data` and (if you run a pool) `pool_data` across, then run `START FIZZY.bat`.

**Signed by:** `FZYe3881b72f7d8de5023518f16eb5d0f1ac69aeaeb` (run VERIFY.bat; it should say OFFICIAL)
