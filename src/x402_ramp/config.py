"""設定の読み込み。写像表・統制ルール・会計取込フォーマットは全て外部ファイル。

コードに写像やしきい値を埋めない（作業指示書 4章）。
"""
from __future__ import annotations

import csv
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path
from typing import Optional

import yaml
from pydantic import BaseModel, ConfigDict, field_validator

from .models import ViolationMode

DEFAULT_CONFIG_DIR = Path(__file__).resolve().parents[2] / "config"


def _dec(value) -> Decimal:
    return value if isinstance(value, Decimal) else Decimal(str(value))


class DecimalSafeLoader(yaml.SafeLoader):
    """YAML の float を Decimal のまま読む（0.10 を 0.1 に丸めない / 二進浮動小数を通さない）。"""


DecimalSafeLoader.add_constructor(
    "tag:yaml.org,2002:float",
    lambda loader, node: Decimal(node.value.replace("_", "")),
)


def load_yaml(path: Path) -> dict:
    return yaml.load(path.read_text(encoding="utf-8"), Loader=DecimalSafeLoader) or {}


class PerTxRules(BaseModel):
    default_max: Decimal
    overrides: dict[str, Decimal] = {}

    @field_validator("default_max", mode="before")
    @classmethod
    def _d(cls, v):
        return _dec(v)

    @field_validator("overrides", mode="before")
    @classmethod
    def _dd(cls, v):
        return {k: _dec(x) for k, x in (v or {}).items()}


class Rules(BaseModel):
    """rules.yaml。"""

    per_tx: PerTxRules
    category_monthly: dict[str, Decimal] = {}
    cost_center_monthly: dict[str, Decimal] = {}
    mode: ViolationMode = ViolationMode.BLOCK

    @field_validator("category_monthly", "cost_center_monthly", mode="before")
    @classmethod
    def _dd(cls, v):
        return {k: _dec(x) for k, x in (v or {}).items()}

    def per_tx_limit(self, category: str) -> Decimal:
        return self.per_tx.overrides.get(category, self.per_tx.default_max)


class Column(BaseModel):
    header: str
    field: str
    values: dict[str, str] = {}
    default: str = ""


class Accounts(BaseModel):
    credit_account: str
    credit_account_name: str = ""
    fallback_debit_account: str
    fallback_debit_account_name: str = ""
    uncategorized_category: str = "uncategorized"
    unassigned_cost_center: str = "unassigned"


class AccountingFormat(BaseModel):
    """accounting_format.yaml（会計ソフト取込の列マッピング）。"""

    model_config = ConfigDict(populate_by_name=True)

    name: str
    encoding: str = "utf-8"
    delimiter: str = ","
    date_format: str = "%Y-%m-%d"
    amount_quantize: str = "0.01"
    include_statuses: list[str] = ["ok", "flagged", "blocked"]
    columns: list[Column]
    accounts: Accounts

    @property
    def headers(self) -> list[str]:
        return [c.header for c in self.columns]


@dataclass(frozen=True)
class VendorMapping:
    vendor: str
    category: str
    account: str
    account_name: str = ""


@dataclass(frozen=True)
class AgentMapping:
    agent_id: str
    cost_center: str
    monthly_limit: Optional[Decimal] = None


@dataclass
class Config:
    rules: Rules
    fmt: AccountingFormat
    vendors: dict[str, VendorMapping] = field(default_factory=dict)
    agents: dict[str, AgentMapping] = field(default_factory=dict)

    @property
    def accounts(self) -> Accounts:
        return self.fmt.accounts


def load_rules(path: Path) -> Rules:
    data = load_yaml(path)
    on_violation = data.pop("on_violation", None) or {}
    if "mode" in on_violation:
        data["mode"] = on_violation["mode"]
    return Rules.model_validate(data)


def load_accounting_format(path: Path) -> AccountingFormat:
    data = load_yaml(path)
    return AccountingFormat.model_validate(data)


def load_vendor_category(path: Path) -> dict[str, VendorMapping]:
    out: dict[str, VendorMapping] = {}
    with path.open(newline="", encoding="utf-8") as fh:
        for row in csv.DictReader(fh):
            vendor = (row.get("vendor") or "").strip()
            if not vendor or vendor.startswith("#"):
                continue
            out[vendor] = VendorMapping(
                vendor=vendor,
                category=(row.get("category") or "").strip(),
                account=(row.get("account") or "").strip(),
                account_name=(row.get("account_name") or "").strip(),
            )
    return out


def load_agent_cost_center(path: Path) -> dict[str, AgentMapping]:
    out: dict[str, AgentMapping] = {}
    with path.open(newline="", encoding="utf-8") as fh:
        for row in csv.DictReader(fh):
            agent_id = (row.get("agent_id") or "").strip()
            if not agent_id or agent_id.startswith("#"):
                continue
            raw_limit = (row.get("monthly_limit") or "").strip()
            out[agent_id] = AgentMapping(
                agent_id=agent_id,
                cost_center=(row.get("cost_center") or "").strip(),
                monthly_limit=_dec(raw_limit) if raw_limit else None,
            )
    return out


def load_config(config_dir: Path | str = DEFAULT_CONFIG_DIR) -> Config:
    config_dir = Path(config_dir)
    return Config(
        rules=load_rules(config_dir / "rules.yaml"),
        fmt=load_accounting_format(config_dir / "accounting_format.yaml"),
        vendors=load_vendor_category(config_dir / "vendor_category.csv"),
        agents=load_agent_cost_center(config_dir / "agent_cost_center.csv"),
    )
