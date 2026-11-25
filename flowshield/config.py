import hashlib
import json
from decimal import Decimal
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, PositiveInt

Address = str


class Cost(BaseModel):
    model_config = ConfigDict(extra="forbid")
    cex_fee: Decimal = Field(ge=0, lt=1)
    cex_slippage: Decimal = Field(ge=0, lt=1)
    dex_slippage: Decimal = Field(ge=0, lt=1)
    gas: Decimal = Field(ge=0)
    reserve: Decimal = Field(ge=0)


class Config(BaseModel):
    model_config = ConfigDict(extra="forbid")
    schema_version: Literal["0.2"]
    chain_id: PositiveInt
    rpc: str
    gate_api: str
    pair: Literal["HSK_USDT"]
    cex_asset_ethereum: Address = Field(default="0xe7c6bf469e97eeb0bfb74c8dbff5bd47d4c1c98a",
                                        pattern=r"^0x[a-fA-F0-9]{40}$")
    factory: Address = Field(pattern=r"^0x[a-fA-F0-9]{40}$")
    quoter: Address = Field(pattern=r"^0x[a-fA-F0-9]{40}$")
    pool: Address = Field(pattern=r"^0x[a-fA-F0-9]{40}$")
    router: Address = Field(pattern=r"^0x[a-fA-F0-9]{40}$")
    base_token: Address = Field(pattern=r"^0x[a-fA-F0-9]{40}$")
    quote_token: Address = Field(pattern=r"^0x[a-fA-F0-9]{40}$")
    base_decimals: int = Field(ge=0, le=18)
    quote_decimals: int = Field(ge=0, le=18)
    pool_fee: int = Field(gt=0, lt=1_000_000)
    session_seconds: PositiveInt
    poll_seconds: int = Field(ge=5, le=60)
    trade_cooldown_seconds: int = Field(default=0, ge=0)
    notional: Decimal = Field(gt=0, le=250)
    capital: Decimal = Field(gt=0, le=1_000_000)
    max_pairs: int = Field(ge=1, le=20)
    max_loss: Decimal = Field(gt=0, le=2)
    enabled: bool
    policies: dict[str, int] = Field(min_length=1)
    costs: dict[str, Cost] = Field(min_length=1)

    @classmethod
    def load(cls, path: Path):
        return cls.model_validate(yaml.safe_load(path.read_text()))

    @property
    def digest(self) -> str:
        values = self.model_dump(mode="json")
        if self.trade_cooldown_seconds == 0:
            # A zero cooldown has the same behavior and digest as a legacy configuration.
            del values["trade_cooldown_seconds"]
        return hashlib.sha256(canonical(values).encode()).hexdigest()


class Changes(BaseModel):
    model_config = ConfigDict(extra="forbid")
    notional: Decimal | None = Field(default=None, gt=0, le=250)
    poll_seconds: int | None = Field(default=None, ge=5, le=60)
    trade_cooldown_seconds: int | None = Field(default=None, ge=0)
    max_loss: Decimal | None = Field(default=None, gt=0, le=2)
    enabled: bool | None = None

    def apply(self, config: Config) -> Config:
        values = self.model_dump(exclude_none=True)
        if not values:
            raise ValueError("변경할 설정이 없습니다.")
        return Config.model_validate(config.model_dump() | values)


def canonical(data) -> str:
    return json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=False, default=str)
