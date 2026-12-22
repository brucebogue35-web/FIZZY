# FIZZY 2.2.0: security release

**Please update.** This release closes several attack routes. Nothing about your coins, wallet or the chain changes.

**Website:** https://brucebogue35-web.github.io/fizzy/
**Official pool:** `http://fizzycoin-cpu.ddns.net:8655`
**Seed node:** `http://fizzycoin-cpu.ddns.net:8645`

- **Checkpoints and a reorg limit:** nodes refuse any chain that rewrites blocks 100 or 120, or more than 50 blocks of history. Renting hash power to undo payments (a 51% attack) no longer works on 2.2.0 nodes.
- **Chain-bloat fix:** payments padded with extra characters are no longer relayed or mined. Before, one payment could carry megabytes of junk, and anyone could change another person's txid.
- **Signature cache:** a payment is checked once, not on every request. This stops attackers tying up a node's CPU.
- **Bad peers banned:** a node that sends invalid blocks or tries a deep reorg is ignored for an hour.
- **Peer replies capped at 64 MB**, and peer addresses learned from strangers must be public, so nobody can make your node probe your home network.
- **Browser protection:** web pages can no longer send commands to FIZZY HQ, the mining dashboard, the node or the pool on your PC.
- **Pool:** computers sending fake shares are blocked for 15 minutes. The wallet unlock locks for 5 minutes after 5 wrong passwords.
- **VERIFY.bat:** an invalid signature now fails the check (before, it still said OK). Planted program files are caught, and it shows whether the release is signed by the official developer address.
- New wallet passwords need at least 10 characters.

Consensus, genesis, the 2% dev fee and the 2% transaction fee are **unchanged**. 2.2.0 works alongside older nodes.

**Upgrading:** unzip into a new folder, copy your `wallet.json` and `fizzy_data` folder across, then run `START FIZZY.bat`.

**Signed by:** `FZYe3881b72f7d8de5023518f16eb5d0f1ac69aeaeb` (run VERIFY.bat; it should say OFFICIAL)
