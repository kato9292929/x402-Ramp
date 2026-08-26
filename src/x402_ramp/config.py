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


class RampPolicyFields(BaseModel):
    """Ramp の応答から値を取り出すパス（ドット区切り）。"""

    id: str = "id"
    name: str = "display_name"
    interval: str = "restrictions.interval"
    monthly_amount: str = "restrictions.limit.amount"
    per_tx_amount: str = "restrictions.transaction_amount_limit.amount"
    currency: str = "restrictions.limit.currency_code"


class RampPolicyConfig(BaseModel):
    paths: list[str] = ["/developer/v1/spend-programs", "/developer/v1/limits"]
    items_key: str = "data"
    next_key: str = "page.next"
    page_size_param: str = "page_size"
    page_size: int = 100
    fields: RampPolicyFields = RampPolicyFields()
    monthly_intervals: list[str] = ["MONTHLY", "MONTH", "monthly"]
    amount_divisor: Decimal = Decimal("100")
    on_failure: str = "cache_then_config"   # cache_then_config / config / fail

    @field_validator("amount_divisor", mode="before")
    @classmethod
    def _d(cls, v):
        return _dec(v)


class RampTransactionsConfig(BaseModel):
    write_path: str = "/developer/v1/transactions"
    idempotency_header: str = "Idempotency-Key"
    amount_multiplier: Decimal = Decimal("100")

    @field_validator("amount_multiplier", mode="before")
    @classmethod
    def _d(cls, v):
        return _dec(v)


class RampConfig(BaseModel):
    """config/ramp_api.yaml。ファイルが無ければこの既定値を使う。"""

    base_url: str = "https://demo-api.ramp.com"
    token_path: str = "/developer/v1/token"
    scopes: list[str] = ["spend_programs:read", "limits:read", "transactions:read"]
    timeout_seconds: float = 15.0
    retries: int = 2
    policy: RampPolicyConfig = RampPolicyConfig()
    transactions: RampTransactionsConfig = RampTransactionsConfig()


@dataclass(frozen=True)
class RampMapping:
    """Ramp のオブジェクト ID と社内キーの対応。"""

    ramp_id: str
    kind: str            # category / cost_center
    internal_key: str
    ramp_name: str = ""


class AccountingSoftwareConfig(BaseModel):
    """freee / MF それぞれの接続先と項目名。"""

    base_url: str
    journal_path: str
    account_field: str = "account_item_code"
    tax_code: object = 0
    adjustment: bool = False
    amount_decimals: int = 0
    idempotency_header: str = ""


class AccountingApiConfig(BaseModel):
    """config/accounting_api.yaml。ファイルが無ければこの既定値を使う。"""

    send_unit: str = "per_event"            # per_event / daily_batch
    fallback_to_file: bool = True
    sent_ledger: str = "ledger_sent.jsonl"
    unsent_ledger: str = "ledger_unsent.jsonl"
    timeout_seconds: float = 15.0
    retries: int = 0
    freee: AccountingSoftwareConfig = AccountingSoftwareConfig(
        base_url="https://api.freee.co.jp", journal_path="/api/1/manual_journals")
    mf: AccountingSoftwareConfig = AccountingSoftwareConfig(
        base_url="https://api.biz.moneyforward.com", journal_path="/accounting/v1/journals",
        account_field="account_code", tax_code="対象外", idempotency_header="Idempotency-Key")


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
    ramp: RampConfig = field(default_factory=RampConfig)
    ramp_mapping: dict[str, RampMapping] = field(default_factory=dict)
    accounting_api: AccountingApiConfig = field(default_factory=AccountingApiConfig)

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


def load_accounting_api_config(path: Path) -> AccountingApiConfig:
    """config/accounting_api.yaml。無ければ既定値。"""
    if not path.exists():
        return AccountingApiConfig()
    return AccountingApiConfig.model_validate(load_yaml(path))


def load_ramp_config(path: Path) -> RampConfig:
    """config/ramp_api.yaml。無ければ既定値。"""
    if not path.exists():
        return RampConfig()
    return RampConfig.model_validate(load_yaml(path))


def load_ramp_mapping(path: Path) -> dict[str, RampMapping]:
    """config/ramp_mapping.csv。無ければ空（写像が無い ID は無視される）。"""
    out: dict[str, RampMapping] = {}
    if not path.exists():
        return out
    with path.open(newline="", encoding="utf-8") as fh:
        for row in csv.DictReader(_strip_comments(fh)):
            ramp_id = (row.get("ramp_id") or "").strip()
            if not ramp_id:
                continue
            out[ramp_id] = RampMapping(
                ramp_id=ramp_id,
                kind=(row.get("kind") or "").strip(),
                internal_key=(row.get("internal_key") or "").strip(),
                ramp_name=(row.get("ramp_name") or "").strip(),
            )
    return out


def _strip_comments(lines):
    for line in lines:
        if not line.lstrip().startswith("#"):
            yield line


def load_config(config_dir: Path | str = DEFAULT_CONFIG_DIR) -> Config:
    config_dir = Path(config_dir)
    return Config(
        rules=load_rules(config_dir / "rules.yaml"),
        fmt=load_accounting_format(config_dir / "accounting_format.yaml"),
        vendors=load_vendor_category(config_dir / "vendor_category.csv"),
        agents=load_agent_cost_center(config_dir / "agent_cost_center.csv"),
        ramp=load_ramp_config(config_dir / "ramp_api.yaml"),
        ramp_mapping=load_ramp_mapping(config_dir / "ramp_mapping.csv"),
        accounting_api=load_accounting_api_config(config_dir / "accounting_api.yaml"),
    )
