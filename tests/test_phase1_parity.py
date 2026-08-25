"""P0 受け入れ条件: 既定フラグの run-all が第1フェーズの出力とバイト一致すること。

比較対象はリポジトリにコミット済みの out/ 成果物（第1フェーズの実行結果）。
"""
from __future__ import annotations

from pathlib import Path

import pytest

from x402_ramp.cli import main

ROOT = Path(__file__).resolve().parents[1]
ARTIFACTS = ["journal.csv", "journal.json", "journal.schema.json", "reconciliation.csv", "warnings.jsonl"]


@pytest.fixture(scope="module")
def default_run(tmp_path_factory) -> Path:
    out = tmp_path_factory.mktemp("parity")
    assert main([
        "run-all",
        "--input", str(ROOT / "samples" / "sample_payments.jsonl"),
        "--config", str(ROOT / "config"),
        "--out", str(out),
        "--env-file", str(out / "absent.env"),
    ]) == 0
    return out


@pytest.mark.parametrize("name", ARTIFACTS)
def test_artifacts_are_byte_identical_to_phase1(default_run, name):
    assert (default_run / name).read_bytes() == (ROOT / "out" / name).read_bytes()


def test_noop_chain_verifier_adds_no_artifact(default_run):
    assert not (default_run / "chain_verification.jsonl").exists()


def test_explicit_default_flags_are_equivalent(tmp_path):
    out = tmp_path / "explicit"
    assert main([
        "run-all",
        "--input", str(ROOT / "samples" / "sample_payments.jsonl"),
        "--config", str(ROOT / "config"),
        "--out", str(out),
        "--signer", "mock", "--policy", "config", "--ledger", "file", "--chain", "noop",
        "--env-file", str(out / "absent.env"),
    ]) == 0
    for name in ARTIFACTS:
        assert (out / name).read_bytes() == (ROOT / "out" / name).read_bytes()
