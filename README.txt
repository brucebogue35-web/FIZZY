FIZZY (FZY) v14 - LAUNCH-READY
==============================

TO LAUNCH MAINNET: read LAUNCH_DOCS\LAUNCH_CHECKLIST.txt, then run LAUNCH.bat once.

Until you run LAUNCH.bat this is still the TEST network: you can mine and try everything.
LAUNCH.bat then:
  - runs the self-test
  - keeps your old test wallet as wallet_testnet_OLD.json and makes a NEW password-protected wallet
    (your developer-fee + mining address; the old one was synced to OneDrive without a password)
  - asks your public IP (seed node) and a genesis headline
  - fees are fixed: developer fee 2% of each block reward, transaction fee 2% of each payment (to the miner)
  - stamps a fresh mainnet genesis block and moves the test chain aside (nothing deleted)
  - signs the release and builds FIZZY_release\FIZZY-1.0.0-mainnet.zip for the public, plus
    ready-to-post README.md, RELEASE_NOTES.md and ANN_BitcoinTalk.txt

Everyday use:
  START FIZZY.bat   FIZZY HQ dashboard (mining, wallet, network, security)
  SEEDNODE.bat      public always-on node (after port forwarding + FIREWALL.bat)
  WALLET.bat        wallet: encrypt, backup, send, offline signing
  VERIFY.bat        check no program file has been changed
  FIZZY.bat         menu with everything

New in v14: transaction fee exactly 2% of each payment (rounded up, paid to the miner), smallest payment
0.005 FZY, developer fee fixed at exactly 2%, exact decimal amounts (no rounding errors), send confirmation.

From v13 (mainnet rules): developer share of the block subsidy enforced by every node,
median-time-past timestamps (stops difficulty cheating), 15-minute future limit, per-IP rate limiting,
connection timeouts, safer reorgs from the fork point, fast startup, built-in seed nodes,
mainnet-only signatures. Everything from v12 (ChaCha20-Poly1305 wallets, integrity manifest,
offline signing, FIZZY HQ) is included.
