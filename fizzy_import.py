"""First run of v14: bring over the wallet, chain and settings from v13, v12, v11 or v10. Copies only, the old folder is not changed."""
import os
import shutil

import sys

here = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, here)
import params

if params.NETWORK == "mainnet":
    pass        # mainnet never imports test wallets or test chains
elif not os.path.exists(os.path.join(here, "wallet.json")):
    root = os.path.dirname(here)
    olds = [root, os.path.join(root, "fizzy_v13"), os.path.join(root, "fizzy_v12"), os.path.join(root, "fizzy_v11"), os.path.join(root, "fizzy_v11", "fizzy_v11"),
            os.path.join(root, "fizzy_v10", "fizzy_v10", "fizzy"), os.path.join(root, "fizzy_v10", "fizzy")]
    for old in olds:
        if os.path.exists(os.path.join(old, "wallet.json")):
            for f in ("wallet.json", "node.txt", "peers.txt", "tuned.json"):
                if os.path.exists(os.path.join(old, f)):
                    shutil.copy2(os.path.join(old, f), os.path.join(here, f))
            d = os.path.join(old, "fizzy_data")
            if os.path.isdir(d) and not os.path.exists(os.path.join(here, "fizzy_data")):
                shutil.copytree(d, os.path.join(here, "fizzy_data"))
            print("Brought over your wallet and chain from", old)
            import json
            if "enc" not in json.load(open(os.path.join(here, "wallet.json"))):
                print("NOTE: your wallet has NO password yet. Open WALLET.bat and choose 5 to encrypt it.")
            break
    else:
        print("No earlier wallet found, a new one will be made.")
