"""P0: CLI の差込口フラグと環境変数の扱い。"""
from __future__ import annotations

from pathlib import Path

import pytest

from x402_ramp.adapters.chain import RPC_ENV
from x402_ramp.adapters.ledger import FREEE_ENV, MF_ENV
from x402_ramp.adapters.policy import RAMP_ENV
from x402_ramp.adapters.signers import X402_ENV
from x402_ramp.cli import build_parser, main
from x402_ramp.settings import load_dotenv, missing_env

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    for name in X402_ENV + RAMP_ENV + FREEE_ENV + MF_ENV + RPC_ENV:
        monkeypatch.delenv(name, raising=False)


def base_args(out: Path) -> list[str]:
    return [
        "--input", str(ROOT / "samples" / "sample_payments.jsonl"),
        "--config", str(ROOT / "config"),
        "--out", str(out),
        "--env-file", str(out / "absent.env"),
    ]


def test_defaults_are_phase1_adapters():
    args = build_parser().parse_args(["run-all"])
    assert (args.signer, args.policy, args.ledger, args.chain) == ("mock", "config", "file", "noop")


@pytest.mark.parametrize("flag, value", [
    ("--signer", "x402"),
    ("--policy", "ramp"),
    ("--ledger", "freee"),
    ("--ledger", "mf"),
    ("--ledger", "ramp"),
    ("--chain", "rpc"),
])
def test_unconfigured_adapter_exits_cleanly(flag, value, tmp_path, capsys):
    rc = main(["run-all", *base_args(tmp_path), flag, value])
    assert rc == 2
    err = capsys.readouterr().err
    assert "error:" in err and "環境変数" in err
    # 途中まで書いて壊れた成果物を残さない
    assert not (tmp_path / "journal.csv").exists()


def test_configured_but_unimplemented_adapter_exits_with_code_3(tmp_path, monkeypatch, capsys):
    for name in RPC_ENV:
        monkeypatch.setenv(name, "https://rpc.example/testnet")
    rc = main(["run-all", *base_args(tmp_path), "--chain", "rpc"])
    assert rc == 3
    assert "未実装" in capsys.readouterr().err


def test_invalid_adapter_name_is_rejected_by_argparse(tmp_path):
    with pytest.raises(SystemExit):
        main(["run-all", *base_args(tmp_path), "--signer", "nope"])


def test_dotenv_is_loaded_without_overriding_existing_env(tmp_path, monkeypatch):
    env_file = tmp_path / ".env"
    env_file.write_text(
        "# comment\nX402_SIGNER_KEY=from-file\nX402_NETWORK=\"base-sepolia\"\n\nBROKEN\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("X402_NETWORK", "from-environment")
    loaded = load_dotenv(env_file)
    assert loaded == {"X402_SIGNER_KEY": "from-file", "X402_NETWORK": "base-sepolia"}
    assert missing_env(["X402_SIGNER_KEY"]) == []
    import os
    assert os.environ["X402_SIGNER_KEY"] == "from-file"
    assert os.environ["X402_NETWORK"] == "from-environment"   # 既存の環境変数が優先


def test_missing_dotenv_is_not_an_error(tmp_path):
    assert load_dotenv(tmp_path / "absent.env") == {}


def test_env_example_lists_every_adapter_variable():
    text = (ROOT / ".env.example").read_text(encoding="utf-8")
    for name in X402_ENV + RAMP_ENV + FREEE_ENV + MF_ENV + RPC_ENV:
        assert f"{name}=" in text, name
    # 値は空のままであること（秘密情報をリポジトリに置かない）
    for line in text.splitlines():
        if "=" in line and not line.strip().startswith("#"):
            assert line.strip().endswith("="), line


def test_ledger_adapters_receive_the_config_directory(tmp_path, monkeypatch):
    """--config で指定したディレクトリが会計ソフト系の sink にも渡ること。"""
    from x402_ramp.adapters import build_ledger
    from x402_ramp.config import load_config

    monkeypatch.setenv("FREEE_API_TOKEN", "t")
    monkeypatch.setenv("FREEE_COMPANY_ID", "1")
    config = load_config(ROOT / "config")
    sink = build_ledger("freee", tmp_path, config.fmt, ROOT / "config")
    assert sink.config_dir == ROOT / "config"
    assert sink.software.journal_path == "/api/1/manual_journals"
    # config_dir を持たない sink（file）にも同じ呼び出しで通る
    assert build_ledger("file", tmp_path, config.fmt, ROOT / "config").name == "file"
