"""模拟盘启动时冻结配置，调整参数时复制创建新盘。"""

import re
import unicodedata
from typing import List, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.services.strategy349_universe import THRESHOLD


class Paper349Config(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False, str_strip_whitespace=True)

    name: str = Field(min_length=1, max_length=48)
    capital: float = Field(default=10000, ge=10, le=1e9)
    risk_pct: float = Field(default=0.1, gt=0)
    # 兼容旧客户端显式传入的比例，新盘只受可用余额约束。
    size_pct: Optional[float] = Field(default=None, gt=0)
    max_positions: int = Field(default=3, ge=1, le=50)
    target_mode: Literal["strategy", "rr", "usdt", "pct"] = "strategy"
    target: float = Field(default=2, gt=0, le=1e9)
    # 默认单账本。旧版客户端显式传入的对照模式保留原记账语义。
    modes: List[Literal["portfolio", "direct", "retest", "market"]] = Field(
        default_factory=lambda: ["portfolio"], min_length=1, max_length=3
    )
    entry_mode: Literal["auto", "direct", "retest", "market"] = "auto"
    side: Literal["both", "long", "short"] = "both"

    min_quote_volume: int = Field(default=THRESHOLD, ge=0, le=10**15, strict=True)
    excluded_symbols: List[str] = Field(default_factory=list, max_length=1000)

    @field_validator("excluded_symbols")
    @classmethod
    def normalize_exclusions(cls, values):
        result = {}
        for raw in values:
            token = unicodedata.normalize("NFKC", raw).strip().upper()
            base = re.sub(r"[-_/]?USDT$", "", token)
            if not base.isalnum() or len(base) > 60:
                raise ValueError("排除币种请填写币名或 USDT 永续合约代码")
            result[base + "USDT"] = None
        return list(result)

    @model_validator(mode="after")
    def validate_parameters(self):
        if "portfolio" in self.modes and len(self.modes) != 1:
            raise ValueError("组合账户不能与旧对照模式混用")
        if len(set(self.modes)) != len(self.modes):
            raise ValueError("同一入场模式只能选一次")
        if self.target_mode in ("rr", "pct") and self.target > 100:
            raise ValueError("净盈亏比和净收益率输入值不能超过 100")
        return self


class Paper349Control(BaseModel):
    model_config = ConfigDict(extra="forbid")
    status: Literal["running", "paused"]
