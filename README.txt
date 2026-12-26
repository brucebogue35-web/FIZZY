FIZZY (FZY) 2.2.2 - MAINNET
===========================

Official pool: http://fizzycoin-cpu.ddns.net:8655
Seed node:     http://fizzycoin-cpu.ddns.net:8645

Everyday use:
  START FIZZY.bat   Starts EVERYTHING: node, your pool (if 'Host my pool' is ticked) and mining (if 'Auto-start
                    mining' is ticked), plus the FIZZY HQ dashboard. A watchdog restarts anything that stops.
                    Pool payouts: type the wallet password once in the HQ Pool panel and press Unlock.
  MINE.bat          miner in a window (Enter = official pool, S = solo, or another pool address)
  POOL.bat          run a mining pool on this PC (port 8655) - other miners join, the pool pays them
  SEEDNODE.bat      public always-on node (after port forwarding + FIREWALL.bat)
  FIREWALL.bat      opens ports 8645 (node) and 8655 (pool) in Windows Firewall
  WALLET.bat        wallet: encrypt, backup, send, offline signing
  VERIFY.bat        check no program file has been changed
  PROTECTION.bat    report: genesis lock, checkpoints, backups (node must be running)
  lock\LOCK_FIZZY.bat / UNLOCK_FIZZY.bat   lock the program files against changes (unlock before updating or signing)
  FIZZY.bat         menu with everything

New in 2.2.2 (protection - same as SHAME COIN and CRIM COIN)
  Genesis lock  - a copy with the developer address, fee law or launch settings changed refuses to start.
  Tamper-proof  - every saved block is fully re-checked at start-up, proof of work included. An edited
                  chain.jsonl is caught; the good blocks are kept and the rest is restored from the backup.
  File guard    - every 10 minutes the node checks chain.jsonl against its checked chain and repairs it.
  Checkpoints   - every 1200th block becomes a local checkpoint once it is 50 blocks deep (new official
                  checkpoint at block 150 too). A chain that disagrees is refused.
  Auto backups  - chain + checkpoints every 10 minutes, one per day kept for 14 days, plus pool balances, in
                  <your user folder>\FIZZY_BACKUPS (outside the FIZZY folder). Pool balances are never restored
                  automatically (an old copy could pay twice).
  File lock     - lock\LOCK_FIZZY.bat stops program files being changed or deleted; UNLOCK_FIZZY.bat undoes it.

New in 2.2.1
  FIZZY HQ      - rebuilt as a scrolling admin dashboard with a menu: warnings, node / pool / payout / miner status,
                  every pool miner, payments, blocks, network hashrate, nodes, wallets, security, logs and links.
                  New Restart pool button.
  Pool fix      - each payout is recorded the moment it is sent. Before, a pool restarted within about 5 seconds
                  of a payout could pay that miner twice. Pool owners should update.

New in 2.2.0 (security)
  Checkpoints + 50-block reorg limit (51% protection), padded payments refused (chain bloat),
  signature cache, bad peers banned for an hour, 64 MB peer reply cap, public-only peer discovery,
  web pages blocked from HQ / node / pool commands, pool share-flood blocking and unlock lockout,
  VERIFY.bat fails on invalid signatures and planted files and shows OFFICIAL for the real signer.

New in 2.1.1
  Addresses     - new seed node and official pool address built in. 1.0.x and 2.1.0 look for the old one: update.
  Payments      - if a block loses to a heavier chain, its payments go back in the queue instead of vanishing.

New in 2.1.0
  Pool mining   - fizzy_pool.py / POOL.bat: shares checked with the real hash, per-computer share difficulty,
                  PPLNS payouts after 10 confirmations, automatic payouts from 1 FZY (2% tx fee per payout),
                  public pool web page. Miners: FIZZY HQ "Pool" switch, or MINE.bat.
  Faster sync   - 500-block batches, next batch downloads while this one is checked, proof-of-work checked on
                  several CPU threads at once, one disk write per batch, one-request fork search for reorgs.
                  Pools and miners check the chain tip every second and drop stale work at once.
  FIZZY HQ      - rebuilt to fit one screen with no scrolling: sync progress, pool panel, tabs for
                  nodes / network / explorer / earnings / security / log.

Unchanged (chain rules): genesis, 2% developer share, 2% transaction fee, rewards, difficulty, wallets.
2.2.1, 2.2.0 and 2.1.1 nodes work with 1.0.x nodes in both directions. LAUNCH.bat is the one-time mainnet launch tool:
mainnet has launched, do not run it again.
