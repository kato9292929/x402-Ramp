"""PolicySource の実装。

既定は config/rules.yaml。RampPolicySource は P2 の差込口スタブ。
Ramp の提供地域（日本での利用可否）が未確認のため、実接続は保留。
"""
from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path
from typing import Optional

from ..config import RampConfig, RampMapping, Rules, load_ramp_config, load_ramp_mapping, load_rules
from ..ports import NotConfigured, PolicySource
from ..ramp_client import RampApiError, RampClient, dig
from ..settings import get_env, missing_env

logger = logging.getLogger("x402_ramp.policy")

# .env.example に並ぶ変数。必須は ID と SECRET（BASE は既定 sandbox）。
RAMP_ENV = ("RAMP_API_KEY", "RAMP_API_SECRET", "RAMP_API_BASE")
RAMP_REQUIRED_ENV = ("RAMP_API_KEY", "RAMP_API_SECRET")


@dataclass
class ConfigPolicySource:
    """config/rules.yaml から Rules を読む（第1フェーズと同一挙動）。"""

    config_dir: Path
    name: str = "config"

    def __post_init__(self) -> None:
        self.config_dir = Path(self.config_dir)

    @property
    def rules_path(self) -> Path:
        return self.config_dir / "rules.yaml"

    def load(self) -> Rules:
        return load_rules(self.rules_path)


@dataclass
class RampPolicySource:
    """Ramp のカテゴリ / cost center / 上限を取得し、内部の Rules に写像する。

    Ramp が持たない項目（per-tx の既定値・違反時モード）は config/rules.yaml をベースに使い、
    Ramp が返した項目だけを上書きする。写像は config/ramp_mapping.csv（Ramp ID -> 社内キー）。

    取得に失敗したときの方針は config/ramp_api.yaml の policy.on_failure で決める:
      cache_then_config  最後に取得できたルール -> 無ければ config（既定・決済は止めない）
      config             常に config へフォールバック
      fail               例外を投げて実行を止める
    """

    config_dir: Path
    name: str = "ramp"
    client: Optional[RampClient] = None
    cache_path: Optional[Path] = None
    ramp: Optional[RampConfig] = None
    mapping: dict = field(default_factory=dict)
    warnings: list = field(default_factory=list)

    def __post_init__(self) -> None:
        self.config_dir = Path(self.config_dir)
        self.ramp = self.ramp or load_ramp_config(self.config_dir / "ramp_api.yaml")
        self.mapping = self.mapping or load_ramp_mapping(self.config_dir / "ramp_mapping.csv")
        if self.cache_path is None:
            self.cache_path = Path("out") / "ramp_policy_cache.json"

        if self.client is None:
            missing = missing_env(RAMP_REQUIRED_ENV)
            if missing:
                raise NotConfigured(
                    "RampPolicySource", missing,
                    hint=("Ramp の Developer API 資格情報（client_id / client_secret）が要ります。"
                          " 既定の接続先は sandbox（https://demo-api.ramp.com）。"
                          " 提供地域の確認前は --policy config を使ってください。"),
                )
            self.client = RampClient(
                base_url=get_env("RAMP_API_BASE", self.ramp.base_url),
                client_id=get_env("RAMP_API_KEY", ""),
                client_secret=get_env("RAMP_API_SECRET", ""),
                token_path=self.ramp.token_path,
                scopes=self.ramp.scopes,
                timeout=self.ramp.timeout_seconds,
                retries=self.ramp.retries,
            )

    # --- 取得と写像 ---------------------------------------------------------
    def _base_rules(self) -> Rules:
        return load_rules(self.config_dir / "rules.yaml")

    def _warn(self, message: str) -> None:
        self.warnings.append(message)
        logger.warning("%s", message)

    def _fetch_items(self) -> list[dict]:
        items: list[dict] = []
        policy = self.ramp.policy
        for path in policy.paths:
            items.extend(
                self.client.paginate(
                    path,
                    items_key=policy.items_key,
                    next_key=policy.next_key,
                    page_size_param=policy.page_size_param,
                    page_size=policy.page_size,
                    allow_404=True,
                )
            )
        return items

    def _to_rules(self, items: list[dict], base: Rules) -> Rules:
        policy = self.ramp.policy
        fields = policy.fields
        divisor = policy.amount_divisor or Decimal("1")
        monthly = {str(v).lower() for v in policy.monthly_intervals}

        category_monthly = dict(base.category_monthly)
        cost_center_monthly = dict(base.cost_center_monthly)
        per_tx_overrides = dict(base.per_tx.overrides)
        mapped = 0

        for item in items:
            ramp_id = str(dig(item, fields.id, "") or "")
            entry: Optional[RampMapping] = self.mapping.get(ramp_id)
            if entry is None:
                self._warn(f"写像表に無い Ramp オブジェクトを無視しました: {ramp_id}"
                           f" ({dig(item, fields.name, '') or 'name不明'})")
                continue
            mapped += 1

            interval = str(dig(item, fields.interval, "") or "").lower()
            monthly_amount = dig(item, fields.monthly_amount)
            if monthly_amount is not None and interval in monthly:
                amount = Decimal(str(monthly_amount)) / divisor
                if entry.kind == "category":
                    category_monthly[entry.internal_key] = amount
                elif entry.kind == "cost_center":
                    cost_center_monthly[entry.internal_key] = amount
            elif monthly_amount is not None:
                self._warn(f"月次以外の上限は取り込みません（{ramp_id}, interval={interval or '不明'}）")

            per_tx_amount = dig(item, fields.per_tx_amount)
            if per_tx_amount is not None and entry.kind == "category":
                per_tx_overrides[entry.internal_key] = Decimal(str(per_tx_amount)) / divisor

        if mapped == 0:
            self._warn("Ramp から取り込めた上限が1件もありません（写像表を確認してください）")

        return base.model_copy(update={
            "category_monthly": category_monthly,
            "cost_center_monthly": cost_center_monthly,
            "per_tx": base.per_tx.model_copy(update={"overrides": per_tx_overrides}),
        })

    # --- キャッシュ ---------------------------------------------------------
    def _write_cache(self, rules: Rules) -> None:
        try:
            self.cache_path.parent.mkdir(parents=True, exist_ok=True)
            self.cache_path.write_text(
                json.dumps(rules.model_dump(mode="json"), ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
            )
        except OSError as exc:  # キャッシュが書けなくても判定は続ける
            self._warn(f"ポリシーキャッシュを書けませんでした: {exc}")

    def _read_cache(self) -> Optional[Rules]:
        if not self.cache_path or not self.cache_path.exists():
            return None
        try:
            return Rules.model_validate(json.loads(self.cache_path.read_text(encoding="utf-8")))
        except Exception as exc:
            self._warn(f"ポリシーキャッシュを読めませんでした: {exc}")
            return None

    # --- PolicySource ------------------------------------------------------
    def load(self) -> Rules:
        base = self._base_rules()
        try:
            rules = self._to_rules(self._fetch_items(), base)
        except RampApiError as exc:
            mode = self.ramp.policy.on_failure
            if mode == "fail":
                raise
            cached = self._read_cache() if mode == "cache_then_config" else None
            if cached is not None:
                self._warn(f"Ramp からポリシーを取得できませんでした（{exc}）。"
                           " 最後に取得できたルールで判定を継続します。")
                return cached
            self._warn(f"Ramp からポリシーを取得できませんでした（{exc}）。"
                       " config/rules.yaml のルールで判定を継続します。")
            return base
        self._write_cache(rules)
        return rules


_ = (PolicySource,)
