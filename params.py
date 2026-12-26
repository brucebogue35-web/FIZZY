"""FIZZY (FZY) network parameters. Fixed at launch: changing them afterwards forks the chain.
The LAUNCH block below is written once by LAUNCH.bat (fizzy_launch.py). Env vars override (tests only)."""
import os

NAME = "FIZZY"
TICKER = "FZY"
COIN = 10 ** 8                      # smallest units per coin
BLOCK_TIME = 1200                   # target seconds per block, per algorithm
REWARD = 50 * COIN                  # initial block reward
HALVING = 420000                    # blocks per halving
RETARGET = 10                       # difficulty window in blocks (per algorithm)
GENESIS_DIFF = int(os.environ.get("FIZZY_GENESIS_DIFF", "2640000"))
RX_KEY = b"FIZZY rx/0 v1"           # RandomX key (fixed; changing it forks the chain)
GENESIS_DIFF_RX = int(os.environ.get("FIZZY_GENESIS_DIFF_RX", "2461200"))
MAX_TARGET = 2 ** 256 - 1
RPC_PORT = 8645
MTP_BLOCKS = 11                     # block time must be later than the median of the last 11 blocks
MAX_FUTURE = 900                    # and at most 15 minutes ahead of the node's clock
ADDR_PREFIX = "FZY"
TX_FEE_BP = 200                     # transaction fee: exactly 2% of the amount sent (rounded up), paid to the miner
MIN_AMOUNT = 500000                 # smallest payment 0.005 FZY (its 2% fee is 0.0001 FZY) - stops dust spam
MAX_TXS = 200                       # transfers per block
MAX_MEMPOOL = 5000
SYNC_INTERVAL = 10                  # seconds between peer sync checks
MAX_BODY = 4 * 1024 * 1024          # largest request a node accepts (bytes)
RATE_LIMIT = 30                     # requests per second allowed from one IP address (localhost exempt)

# ===== LAUNCH BLOCK (written by fizzy_launch.py) =====
NETWORK = 'mainnet'
GENESIS_TIME = 1797759046
GENESIS_MSG = '2026-12-20 FIZZHASH'
DEV_ADDRESS = 'FZY6057dc595a7f6084976269c7b8cc3a5349859de7'
DEV_FEE_BP = 200
SEEDS = ['http://fizzycoin-cpu.ddns.net:8645', 'http://118.82.143.142:8645']
# ===== END LAUNCH BLOCK =====

# Official FIZZY pool (not a chain rule - miners can still choose solo or any other pool)
OFFICIAL_POOL = "http://fizzycoin-cpu.ddns.net:8655"

# ===== 2.2.0 SECURITY (node policy, not chain rules: blocks and payments valid before are still valid) =====
# Releases are signed by this address. VERIFY.bat says "OFFICIAL" only for this signer.
OFFICIAL_SIGNER = "FZYe3881b72f7d8de5023518f16eb5d0f1ac69aeaeb"
# Checkpoints: blocks every FIZZY node knows by heart. A chain that disagrees at any of these heights is
# refused, however much work it claims, so nobody can rent hash power and rewrite history before them.
CHECKPOINTS = {
    100: "000002da41369d86041269389f1adaaeacacee05cf8815d4c635088ea01ad368",
    120: "00000228a7a129e6571c7c495138faca3bdb582373c74c3b23a8e095923385e6",
    150: "0000016ade5f2b231b29e13d0331091aae539762fbd587e9243f36676db5b5c9",     # 2.2.2
} if NETWORK == "mainnet" else {}
# Deepest automatic reorg a node accepts (blocks). Anything deeper is refused and logged: that is what a
# 51% / double-spend attack looks like. About a day of blocks at today's rate.
MAX_REORG = 50
MAX_TX_BYTES = 1024                 # relay policy: a normal payment is about 400 bytes; bigger ones are not relayed
BAN_SECONDS = 3600                  # a peer that sends invalid blocks is ignored this long

# ===== 2.2.2 PROTECTION (same as SHAME COIN and CRIM COIN; node policy, not chain rules) =====
# The official FIZZY genesis block. It commits to DEV_ADDRESS and the 2% / 2% fee law, so a copy with any of
# those changed has a different genesis and refuses to start (see fizzy_protect.check_genesis).
MAINNET_GENESIS_HASH = "e3c0171998eff48f1d529bd2d70d6e3fc7c4c27ebdb511229f83b66ab14c1b66"
AUTO_CHECKPOINT_EVERY = 1200        # every 1200th block becomes a local checkpoint once MAX_REORG blocks deep
BACKUP_EVERY = 600                  # seconds between automatic backups (to <user folder>/FIZZY_BACKUPS)

# ===== FIZZY LAW =====
# On mainnet these two fees are law: exactly 2% and 2%. They are written into the genesis block itself
# (see fizzy_node.make_genesis), so a node with any other fee has a different genesis and can never join
# the real FIZZY network. Test overrides below work ONLY on testnet and are ignored on mainnet.
LAW_DEV_FEE_BP = 200                # developer fee: 2.00% of every block subsidy
LAW_TX_FEE_BP = 200                 # transaction fee: 2.00% of every payment, paid to the miner
if NETWORK == "testnet":
    DEV_ADDRESS = os.environ.get("FIZZY_DEV_ADDRESS", DEV_ADDRESS)
    DEV_FEE_BP = int(os.environ.get("FIZZY_DEV_FEE_BP", DEV_FEE_BP))     # basis points: 200 = 2.00%
# signed-message prefix: binds every signature to this exact network (mainnet != testnet != other coins)
TX_DOMAIN = ("FIZZY/FZY %s transfer v1\0" % NETWORK).encode()


def tx_fee(amount_units):
    """The one and only valid fee for a payment: 2% of the amount, rounded up to the smallest unit."""
    return (amount_units * TX_FEE_BP + 9999) // 10000


MIN_FEE = tx_fee(MIN_AMOUNT)        # 10000 units = 0.0001 FZY


def dev_share(reward_units):
    """Part of a block reward (subsidy only, never tx fees) that goes to the developer address."""
    return reward_units * DEV_FEE_BP // 10000 if DEV_ADDRESS else 0
