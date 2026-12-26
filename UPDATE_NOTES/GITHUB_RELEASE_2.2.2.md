# FIZZY 2.2.2: chain protection

**Recommended for everyone, especially seed nodes and pools.** Includes everything in 2.2.1 and 2.2.0.

**Website:** https://brucebogue35-web.github.io/fizzy/
**Official pool:** `http://fizzycoin-cpu.ddns.net:8655`
**Seed node:** `http://fizzycoin-cpu.ddns.net:8645`

FIZZY now has the same protection as SHAME COIN and CRIM COIN:

- **Genesis lock:** a copy with the developer address, fee law or launch settings changed refuses to start.
- **Tamper-proof blocks:** every saved block is fully re-checked at start-up, proof of work included. An edited chain file is caught and repaired.
- **File guard:** the node checks its chain file every 10 minutes and repairs it if anything else changed it.
- **Checkpoints every 1200 blocks:** each node locks in every 1200th block once it is 50 deep. New official checkpoint at block 150.
- **Automatic backups:** chain, checkpoints and pool balances every 10 minutes to `FIZZY_BACKUPS` in your user folder, with daily copies kept for 14 days. Lost or edited blocks are restored automatically.
- **Program-file lock:** `lock\LOCK_FIZZY.bat` stops program files being changed or deleted.
- **PROTECTION.bat:** one-click report of all of the above.

Consensus, genesis, the 2% dev fee and the 2% transaction fee are **unchanged**. 2.2.2 works alongside older nodes.

**Upgrading:** close FIZZY, unzip into a new folder, copy your `wallet.json`, `fizzy_data` and (if you run a pool) `pool_data` across, then run `START FIZZY.bat`.

**Signed by:** `FZYe3881b72f7d8de5023518f16eb5d0f1ac69aeaeb` (run VERIFY.bat; it should say OFFICIAL)
