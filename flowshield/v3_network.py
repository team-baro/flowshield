"""Pinned venue bundles. Only the dedicated testnet command selects chain 133."""
from dataclasses import dataclass

@dataclass(frozen=True)
class Network:
    chain_id: int
    rpc_url: str
    rest_origin: str
    ws_url: str
    factory: str
    router: str
    quoter: str
    usdt: str
    assets: dict[str, tuple[str, str, int]]
    source: str
    credential_prefix: str
    fee: int = 3000


MAINNET = Network(
    177, "https://mainnet.hsk.xyz", "https://api-glb.hashkey.com",
    "wss://stream-glb.hashkey.com/quote/ws/v1",
    "0x972ca9d1662f5e029cd18327d29026532e84c742",
    "0x2c16f75b95cf1390c328ab70e2cee7f4b80bd8f3",
    "0x603f70466fddbe3f238220b9a74fff419a2bbfdd",
    "0xf1b50ed67a9e2cc94ad3c477779e2d4cbfff9029",
    {
        "ETH": (
            "0xefd4bc9afd210517803f293ababd701caeecdfd0",
            "0xb92b79ed6b370d5cfee2e14b1d0983c258304c16",
            18,
        ),
        "BTC": (
            "0x6119ca49a79f5825c8b345f8d7ac36b272565b14",
            "0xd9ea2ce468957ba49ccc38c4758ed6ecd561449a",
            8,
        ),
    },
    "hashkey-global-ws+hsk-mainnet", "FLOWSHIELD_GLOBAL",
)
TESTNET = Network(
    133, "https://testnet.hsk.xyz", "https://api-glb.sim.hashkeydev.com",
    "wss://stream-glb.sim.hashkeydev.com/quote/ws/v1",
    "0x2dc2c21d1049f786c535bf9d45f999db5474f3a0",
    "0xa6914e66690c6794244b5f66a09eaebf66254237",
    "0x73820d9ee5bf1bfcd429580320fc7a374e8fa1cc",
    "0x5a59130edc19ee24151d2e87464e053eea5cc1cd",
    {
        "ETH": ("0x6dbf8fe17c6cd855119945d17f6890c97d9f6d49", "0xb0875232303b21b1f5f3e6d4958cba3c3d595107", 18),
        "BTC": ("0xe82ca07081a5ddce2ec220f81156ae8a18cd14d8", "0xa6c3aaf23053b788cb9e8c4e29b8de1bbe27c93f", 8),
    },
    "hashkey-global-sim+hsk-testnet", "FLOWSHIELD_SIM",
)
ACTIVE = MAINNET
