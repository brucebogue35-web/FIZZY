# FIZZY 1.0.4 - live connected nodes

**Every node now shows who it is connected to, live.**

- New **Connected nodes** panel in FIZZY HQ and the mining dashboard. Each node gets its own cell.
- Cells refresh every 3 seconds. Each one shows: connected or not, address, direction (OUT / IN / BOTH), block height (✓ when in sync), version, ping and last seen.
- The first cell is your own node, showing its port, height and how many nodes are connected.
- Nodes behind a router now show up on the seed node too. Each node says hello to its peers every 3 seconds.
- A node that stops shows as not reachable within seconds. Nodes that connect in drop off the list 15 seconds after they go quiet.
- Syncing now uses the live 3-second peer data, so a node that falls behind catches up faster.
- Peer addresses are checked more strictly.

Works with 1.0.0 to 1.0.3 nodes. Older nodes still connect and sync. They show up in the panel when this node connects to them, but nodes behind a router only appear once they update to 1.0.4.

Consensus, genesis and the 2% / 2% fee law are unchanged. There is no new chain.

**Download:** FIZZY-1.0.4-mainnet.zip
**SHA-256:** (add after building the release zip)
**Signed by:** `FZYe3881b72f7d8de5023518f16eb5d0f1ac69aeaeb`. Run VERIFY.bat to check.

**New release signing key.** From 1.0.4, releases are signed by `FZYe3881b72f7d8de5023518f16eb5d0f1ac69aeaeb` instead of `FZY6057dc595a7f6084976269c7b8cc3a5349859de7`. The 2% dev fee address is part of the chain rules and does not change.

**Upgrading:** close FIZZY, unzip over your folder (keep your `wallet.json` and `fizzy_data`), then run `START FIZZY.bat`.
