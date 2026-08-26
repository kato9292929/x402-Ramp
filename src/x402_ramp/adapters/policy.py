"""PolicySource の実装。

既定は config/rules.yaml。RampPolicySource は P2 の差込口スタブ。
Ramp の提供地域（日本での利用可否）が未確認のため、実接続は保留。
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from ..config import Rules, load_rules
from ..ports import NotConfigured, PolicySource
from ..settings import missing_env

RAMP_ENV = ("RAMP_API_KEY", "RAMP_API_BASE")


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
    """P2: Ramp のカテゴリ / cost center / 上限を Rules へ写像する（未実装）。

    着手前に「Ramp API が日本の事業者で利用可能か」の確認が必要（README 未確認事項）。
    """

    config_dir: Path
    name: str = "ramp"

    def __post_init__(self) -> None:
        self.config_dir = Path(self.config_dir)
        missing = missing_env(RAMP_ENV)
        if missing:
            raise NotConfigured(
                "RampPolicySource", missing,
                hint="P2（Ramp API 連携）で実装します。提供地域の確認前は --policy config を使ってください。",
            )

    def load(self) -> Rules:  # pragma: no cover - P2 で実装
        raise NotImplementedError(
            "RampPolicySource.load は P2（Ramp ポリシー読取）で実装します。"
        )


_ = (PolicySource,)
