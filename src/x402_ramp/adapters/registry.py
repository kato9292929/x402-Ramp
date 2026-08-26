"""アダプタ名 -> 実装の解決。CLI フラグと環境変数から差込口を組み立てる。

既定は第1フェーズと同じ mock / config / file / noop。
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from ..config import AccountingFormat, Rules
from ..ports import ChainVerifier, LedgerSink, PolicySource, SignerPort
from .chain import NoopChainVerifier, RpcChainVerifier
from .ledger import FileLedgerSink, FreeeLedgerSink, MfLedgerSink
from .ramp_ledger import RampLedgerSink
from .policy import ConfigPolicySource, RampPolicySource
from .signers import MockSignerAdapter, X402Signer

DEFAULTS = {"signer": "mock", "policy": "config", "ledger": "file", "chain": "noop"}

SIGNERS: dict[str, Callable[[], SignerPort]] = {
    "mock": MockSignerAdapter,
    "x402": X402Signer,
}
POLICIES: dict[str, Callable[[Path], PolicySource]] = {
    "config": ConfigPolicySource,
    "ramp": RampPolicySource,
}
LEDGERS: dict[str, Callable[[Path, AccountingFormat], LedgerSink]] = {
    "file": FileLedgerSink,
    "freee": FreeeLedgerSink,
    "mf": MfLedgerSink,
    "ramp": RampLedgerSink,
}
CHAINS: dict[str, Callable[[], ChainVerifier]] = {
    "noop": NoopChainVerifier,
    "rpc": RpcChainVerifier,
}


def _resolve(table: dict, kind: str, name: str):
    try:
        return table[name]
    except KeyError:
        raise ValueError(f"未知の {kind}: '{name}'（選択肢: {', '.join(sorted(table))}）") from None


def build_signer(name: str = DEFAULTS["signer"]) -> SignerPort:
    return _resolve(SIGNERS, "signer", name)()


def build_policy(name: str, config_dir: Path) -> PolicySource:
    return _resolve(POLICIES, "policy", name)(Path(config_dir))


def build_ledger(name: str, out_dir: Path, fmt: AccountingFormat,
                 config_dir: Path | None = None) -> LedgerSink:
    factory = _resolve(LEDGERS, "ledger", name)
    kwargs = {}
    if config_dir is not None and "config_dir" in getattr(factory, "__dataclass_fields__", {}):
        kwargs["config_dir"] = Path(config_dir)
    return factory(Path(out_dir), fmt, **kwargs)


def build_chain(name: str = DEFAULTS["chain"]) -> ChainVerifier:
    return _resolve(CHAINS, "chain", name)()


@dataclass
class Adapters:
    signer: SignerPort
    policy: PolicySource
    ledger: LedgerSink
    chain: ChainVerifier
    _rules: Rules | None = None

    def rules(self) -> Rules:
        """PolicySource から Rules を取得する（1実行につき1回だけ読む）。"""
        if self._rules is None:
            self._rules = self.policy.load()
        return self._rules

    @property
    def summary(self) -> str:
        return (f"signer={self.signer.name} policy={self.policy.name} "
                f"ledger={self.ledger.name} chain={self.chain.name}")

    @property
    def is_default(self) -> bool:
        return {
            "signer": self.signer.name, "policy": self.policy.name,
            "ledger": self.ledger.name, "chain": self.chain.name,
        } == DEFAULTS


def build_adapters(*, signer: str, policy: str, ledger: str, chain: str,
                   config_dir: Path, out_dir: Path, fmt: AccountingFormat) -> Adapters:
    return Adapters(
        signer=build_signer(signer),
        policy=build_policy(policy, config_dir),
        ledger=build_ledger(ledger, out_dir, fmt, config_dir),
        chain=build_chain(chain),
    )
