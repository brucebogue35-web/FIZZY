# FIZZY 2.1.0 - pool mining, faster sync, one-screen HQ

## Pool mining
- New `fizzy_pool.py` + `POOL.bat`: run a FIZZY pool on port 8655. Every share is checked with the real hash.
- PPLNS payouts (last 2 x block difficulty of shares), credited after 10 confirmations, orphans pay nothing.
- Automatic payouts from 1 FZY. The network's 2% transaction fee comes out of each payout. Pool fee 0% by default.
- Share difficulty per computer (about one share every 15 s). Each miner gets its own job, so no work is duplicated.
- Pool web page: open the pool address in a browser to see pool hashrate, blocks, payouts and your own balance.
- Miners: FIZZY HQ now has a **Solo / Pool** switch, and `MINE.bat` asks for a pool address.

## Faster syncing
- Blocks download 500 at a time; the next batch downloads while the current one is checked.
- Proof-of-work is checked on several CPU threads at once (all threads minus 2, up to 12). Each batch is written to disk in one go.
- Reorgs find the fork point with one request instead of up to 2,000.
- Miners and pools check the chain tip every second and switch to new work at once after a new block.
- Test (2,000 blocks, half RandomX, on a 2-thread machine): 1.0.4 took 36 s, 2.1.0 took 18-20 s. More CPU threads means more speed-up.

## FIZZY HQ
- Rebuilt to fit one screen with no scrolling (checked at 1280x650, 1366x768 and 1920x1080).
- New sync panel (progress, blocks/s, time left) and pool panel (your hashrate, share, pending, owed, paid, pool blocks).

## Compatibility
Consensus, genesis, the 2% dev fee and the 2% transaction fee are **unchanged**. No new chain; coins and wallets are safe.
2.1.0 and 1.0.x nodes sync with each other in both directions.

**Download:** FIZZY-2.1.0-mainnet.zip
**Signed by:** `FZYe3881b72f7d8de5023518f16eb5d0f1ac69aeaeb` (run VERIFY.bat)
