"""P0: ポート（差込口）の既定実装と、実接続スタブの振る舞い。"""
from __future__ import annotations

import csv
from decimal import Decimal
from pathlib import Path

import pytest
from conftest import make_event

from x402_ramp.adapters import (
    DEFAULTS,
    ConfigPolicySource,
    FileLedgerSink,
    FreeeLedgerSink,
    MfLedgerSink,
    MockSignerAdapter,
    NoopChainVerifier,
    RampPolicySource,
    RpcChainVerifier,
    X402Signer,
    build_adapters,
    build_chain,
    build_ledger,
    build_policy,
    build_signer,
)
from x402_ramp.adapters.chain import RPC_ENV
from x402_ramp.adapters.ledger import FREEE_ENV, MF_ENV
from x402_ramp.adapters.policy import RAMP_ENV, RAMP_REQUIRED_ENV
from x402_ramp.adapters.signers import X402_ENV, X402_REQUIRED_ENV
from x402_ramp.config import load_config
from x402_ramp.control import ControlEngine
from x402_ramp.journalize import journalize
from x402_ramp.models import ControlStatus, ViolationMode
from x402_ramp.ports import (
    ChainVerifier,
    LedgerSink,
    NotConfigured,
    PolicySource,
    SignerPort,
    VerifyStatus,
)
from x402_ramp.wrapper import X402PaymentWrapper

CONFIG_DIR = Path(__file__).resolve().parents[1] / "config"


@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    """実接続用の環境変数が実行環境に残っていてもスタブのテストが揺れないようにする。"""
    for name in X402_ENV + RAMP_ENV + FREEE_ENV + MF_ENV + RPC_ENV:
        monkeypatch.delenv(name, raising=False)


# --- 既定実装がポートを満たすこと ------------------------------------------
def test_default_adapters_satisfy_their_ports(config, tmp_path):
    assert isinstance(MockSignerAdapter(), SignerPort)
    assert isinstance(ConfigPolicySource(CONFIG_DIR), PolicySource)
    assert isinstance(FileLedgerSink(tmp_path, config.fmt), LedgerSink)
    assert isinstance(NoopChainVerifier(), ChainVerifier)


def test_registry_defaults_match_phase1_behaviour(config, tmp_path):
    adapters = build_adapters(config_dir=CONFIG_DIR, out_dir=tmp_path, fmt=config.fmt, **DEFAULTS)
    assert adapters.is_default
    assert adapters.summary == "signer=mock policy=config ledger=file chain=noop"


def test_unknown_adapter_name_is_rejected(config, tmp_path):
    with pytest.raises(ValueError, match="未知の signer"):
        build_signer("nope")
    with pytest.raises(ValueError, match="未知の policy"):
        build_policy("nope", CONFIG_DIR)
    with pytest.raises(ValueError, match="未知の ledger"):
        build_ledger("nope", tmp_path, config.fmt)
    with pytest.raises(ValueError, match="未知の chain"):
        build_chain("nope")


# --- SignerPort ------------------------------------------------------------
def test_mock_signer_adapter_keeps_call_counting():
    signer = MockSignerAdapter()
    assert signer.call_count == 0
    signature = signer.sign(make_event("ev1"))
    assert signature.endswith("ev1")
    assert signer.call_count == 1 and signer.calls == ["ev1"]


def test_wrapper_accepts_signer_port_and_still_blocks_before_signing():
    signer = MockSignerAdapter()
    engine = ControlEngine(rules=ConfigPolicySource(CONFIG_DIR).load(), mode=ViolationMode.BLOCK)
    wrapper = X402PaymentWrapper(engine=engine, sign_fn=signer)
    blocked = wrapper.pay(make_event("ng", amount="1.01"))
    assert blocked.decision.status is ControlStatus.BLOCKED
    assert signer.call_count == 0
    allowed = wrapper.pay(make_event("ok", amount="1.00"))
    assert allowed.signed and signer.call_count == 1


# --- PolicySource ----------------------------------------------------------
def test_config_policy_source_returns_same_rules_as_config(config):
    rules = ConfigPolicySource(CONFIG_DIR).load()
    assert rules.per_tx.default_max == config.rules.per_tx.default_max
    assert rules.category_monthly == config.rules.category_monthly
    assert rules.cost_center_monthly == config.rules.cost_center_monthly
    assert rules.mode == config.rules.mode


# --- LedgerSink ------------------------------------------------------------
def test_file_ledger_sink_writes_and_validates(tmp_path, config):
    lines = journalize([make_event("ev1"), make_event("ev2", amount="1.00")], config)
    result = FileLedgerSink(tmp_path, config.fmt).write(lines)
    assert result.ok and result.sink == "file"
    assert result.written == len(lines) and result.skipped == 0
    assert [p.name for p in result.artifacts] == ["journal.csv", "journal.json", "journal.schema.json"]
    with (tmp_path / "journal.csv").open(encoding=config.fmt.encoding, newline="") as fh:
        assert len(list(csv.DictReader(fh))) == len(lines)


def test_file_ledger_sink_counts_filtered_rows_as_skipped(tmp_path, config):
    lines = journalize([make_event("ev1")], config)
    blocked = [l.model_copy(update={"control_status": ControlStatus.BLOCKED}) for l in lines]
    fmt = config.fmt.model_copy(deep=True)
    fmt.include_statuses = ["ok"]
    result = FileLedgerSink(tmp_path, fmt).write(blocked)
    assert result.written == 0 and result.skipped == len(blocked)


def test_file_ledger_sink_is_idempotent(tmp_path, config):
    lines = journalize([make_event("ev1")], config)
    sink = FileLedgerSink(tmp_path, config.fmt)
    first = sink.write(lines)
    before = (tmp_path / "journal.csv").read_bytes()
    second = sink.write(lines)
    assert (tmp_path / "journal.csv").read_bytes() == before
    assert first.written == second.written


# --- ChainVerifier ---------------------------------------------------------
def test_noop_chain_verifier_skips_without_touching_amounts():
    event = make_event("ev1", amount="0.25")
    result = NoopChainVerifier().verify(event)
    assert result.status is VerifyStatus.SKIPPED
    assert result.is_problem is False
    assert result.observed_amount is None
    assert event.amount == Decimal("0.25")


# --- 実接続スタブ ----------------------------------------------------------
@pytest.mark.parametrize(
    "factory, env_names",
    [
        (lambda: X402Signer(), X402_REQUIRED_ENV),
        (lambda: RampPolicySource(CONFIG_DIR), RAMP_REQUIRED_ENV),
        (lambda: RpcChainVerifier(), RPC_ENV),
    ],
)
def test_stubs_raise_not_configured_without_env(factory, env_names):
    with pytest.raises(NotConfigured) as excinfo:
        factory()
    assert set(excinfo.value.missing) == set(env_names)


@pytest.mark.parametrize("sink_cls, env_names", [(FreeeLedgerSink, FREEE_ENV), (MfLedgerSink, MF_ENV)])
def test_ledger_stubs_raise_not_configured_without_env(sink_cls, env_names, tmp_path, config):
    with pytest.raises(NotConfigured) as excinfo:
        sink_cls(tmp_path, config.fmt)
    assert set(excinfo.value.missing) == set(env_names)


def test_configured_stub_fails_loudly_as_not_implemented(monkeypatch):
    """設定は揃っているが実装がまだの差込口（オンチェーン照合）は NotImplementedError で落ちる。"""
    from conftest import make_event

    for name in RPC_ENV:
        monkeypatch.setenv(name, "https://rpc.example/testnet")
    verifier = RpcChainVerifier()
    assert isinstance(verifier, ChainVerifier)
    with pytest.raises(NotImplementedError, match="未実装"):
        verifier.verify(make_event("ev1"))


def test_not_configured_message_names_the_missing_variables():
    with pytest.raises(NotConfigured) as excinfo:
        X402Signer()
    message = str(excinfo.value)
    assert "X402_SIGNER_KEY" in message
    assert "--signer mock" in message
