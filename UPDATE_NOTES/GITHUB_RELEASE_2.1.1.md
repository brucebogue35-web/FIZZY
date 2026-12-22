# FIZZY 2.1.1: new addresses, payments survive a reorg

**Please update.** The seed node moved on 22 December 2026. Older versions still look for the old address and can end up on a separate chain.

**Website:** https://brucebogue35-web.github.io/fizzy/
**Official pool:** `http://fizzycoin-cpu.ddns.net:8655`
**Seed node:** `http://fizzycoin-cpu.ddns.net:8645`

- **New seed node address** built in, as a name instead of a raw IP, so it can follow future IP changes.
- **Official pool built in:** in FIZZY HQ choose Pool and leave the box empty, or press Enter in `MINE.bat`.
- **Lost-payment fix:** when a block is replaced by a heavier chain, its payments go back in the queue and are confirmed again. Before, they disappeared from that node and had to be sent again.
- A node reachable under two addresses is listed once in FIZZY HQ.

Consensus, genesis, the 2% dev fee and the 2% transaction fee are **unchanged**. Coins and wallets are safe.

**Upgrading:** unzip into a new folder, copy your `wallet.json` and `fizzy_data` folder across, then run `START FIZZY.bat`.

**Signed by:** `FZYe3881b72f7d8de5023518f16eb5d0f1ac69aeaeb` (run VERIFY.bat)
