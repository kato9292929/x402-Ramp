"""P2: Ramp からのポリシー読取と、取得失敗時のフォールバック。"""
from __future__ import annotations

import json
from decimal import Decimal
from pathlib import Path

import pytest
from fake_ramp import CLIENT_ID, CLIENT_SECRET, TOKEN, fake_ramp_server, spend_program

from x402_ramp.adapters.policy import RAMP_REQUIRED_ENV, ConfigPolicySource, RampPolicySource
from x402_ramp.config import load_ramp_config
from x402_ramp.ports import NotConfigured, PolicySource
from x402_ramp.ramp_client import RampApiError, RampClient

ROOT = Path(__file__).resolve().parents[1]
CONFIG_DIR = ROOT / "config"
PROGRAMS_PATH = "/developer/v1/spend-programs"
LIMITS_PATH = "/developer/v1/limits"


@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    for name in ("RAMP_API_KEY", "RAMP_API_SECRET", "RAMP_API_BASE"):
        monkeypatch.delenv(name, raising=False)


def client_for(server, **kwargs) -> RampClient:
    ramp = load_ramp_config(CONFIG_DIR / "ramp_api.yaml")
    return RampClient(
        base_url=server.url, client_id=CLIENT_ID, client_secret=CLIENT_SECRET,
        token_path=ramp.token_path, scopes=ramp.scopes, timeout=5.0, retries=0, **kwargs
    )


def source_for(server, tmp_path, **kwargs) -> RampPolicySource:
    return RampPolicySource(
        config_dir=CONFIG_DIR, client=client_for(server), cache_path=tmp_path / "cache.json", **kwargs
    )


def default_pages() -> dict:
    return {
        PROGRAMS_PATH: [{
            "data": [
                spend_program("sp_data_feeds", "Data feeds", 25_000),          # 250.00
                spend_program("sp_search_apis", "Search APIs", 7_500, per_tx_cents=200),
                spend_program("sp_unmapped", "Marketing", 100_000),            # 写像表に無い
            ],
            "page": {"next": None},
        }],
        LIMITS_PATH: [{
            "data": [
                spend_program("lim_research", "Research team", 40_000),        # 400.00
                spend_program("lim_ops", "Ops team", 12_000),                  # 120.00
            ],
            "page": {"next": None},
        }],
    }


def test_requires_client_credentials():
    with pytest.raises(NotConfigured) as excinfo:
        RampPolicySource(CONFIG_DIR)
    assert excinfo.value.missing == list(RAMP_REQUIRED_ENV)


def test_maps_ramp_limits_into_rules(tmp_path):
    with fake_ramp_server(pages=default_pages()) as server:
        source = source_for(server, tmp_path)
        assert isinstance(source, PolicySource)
        rules = source.load()

    assert rules.category_monthly["data"] == Decimal("250.00")
    assert rules.category_monthly["search"] == Decimal("75.00")
    assert rules.cost_center_monthly["research"] == Decimal("400.00")
    assert rules.cost_center_monthly["ops"] == Decimal("120.00")
    # per-tx は Ramp が返したカテゴリだけ上書き。返さない項目は config のまま
    assert rules.per_tx.overrides["search"] == Decimal("2.00")
    assert rules.per_tx.overrides["compute"] == Decimal("5.00")
    assert rules.per_tx.default_max == Decimal("1.00")
    # Ramp が触れない設定（違反時モード）は config/rules.yaml の値を保つ
    assert rules.mode.value == "block"


def test_unmapped_ramp_objects_are_warned_and_ignored(tmp_path):
    with fake_ramp_server(pages=default_pages()) as server:
        source = source_for(server, tmp_path)
        source.load()
    assert any("sp_unmapped" in w for w in source.warnings)


def test_non_monthly_intervals_are_not_imported(tmp_path):
    pages = {PROGRAMS_PATH: [{"data": [spend_program("sp_data_feeds", "Data", 99_900, interval="DAILY")],
                              "page": {"next": None}}]}
    with fake_ramp_server(pages=pages) as server:
        source = source_for(server, tmp_path)
        rules = source.load()
    assert rules.category_monthly["data"] == Decimal("200.00")   # config の値のまま
    assert any("月次以外" in w for w in source.warnings)


def test_token_is_fetched_once_and_reused(tmp_path):
    with fake_ramp_server(pages=default_pages()) as server:
        source = source_for(server, tmp_path)
        source.load()
        source.load()
        token_requests = [r for r in server.requests if r["path"].endswith("/token")]
    assert len(token_requests) == 1
    assert token_requests[0]["body"]["grant_type"] == ["client_credentials"]
    listing = [r for r in server.requests if r["path"] == PROGRAMS_PATH]
    assert listing[0]["headers"]["Authorization"] == f"Bearer {TOKEN}"


def test_missing_endpoint_is_tolerated(tmp_path):
    pages = {PROGRAMS_PATH: [{"data": [spend_program("sp_data_feeds", "Data", 25_000)], "page": {}}]}
    with fake_ramp_server(pages=pages) as server:      # /limits は 404
        rules = source_for(server, tmp_path).load()
    assert rules.category_monthly["data"] == Decimal("250.00")


def test_pagination_is_followed(tmp_path):
    pages = {
        PROGRAMS_PATH: [
            {"data": [spend_program("sp_data_feeds", "Data", 25_000)],
             "page": {"next": f"{PROGRAMS_PATH}?page=1"}},
            {"data": [spend_program("sp_compute", "Compute", 60_000)], "page": {"next": None}},
        ],
    }
    with fake_ramp_server(pages=pages) as server:
        rules = source_for(server, tmp_path).load()
    assert rules.category_monthly["compute"] == Decimal("600.00")


def test_cache_is_used_when_ramp_is_unavailable(tmp_path):
    cache = tmp_path / "cache.json"
    with fake_ramp_server(pages=default_pages()) as server:
        source_for(server, tmp_path).load()
    assert cache.exists()

    with fake_ramp_server(pages={}, token_status=500, token_body={"error": "boom"}) as server:
        source = source_for(server, tmp_path)
        rules = source.load()
    assert rules.category_monthly["data"] == Decimal("250.00")     # 直近に取得できた値
    assert any("最後に取得できたルール" in w for w in source.warnings)


def test_falls_back_to_config_without_cache(tmp_path):
    with fake_ramp_server(pages={}, token_status=500, token_body={"error": "boom"}) as server:
        source = source_for(server, tmp_path)
        rules = source.load()
    assert rules.category_monthly["data"] == Decimal("200.00")     # config/rules.yaml の値
    assert any("config/rules.yaml" in w for w in source.warnings)


def test_fail_mode_raises(tmp_path):
    ramp = load_ramp_config(CONFIG_DIR / "ramp_api.yaml")
    ramp = ramp.model_copy(update={"policy": ramp.policy.model_copy(update={"on_failure": "fail"})})
    with fake_ramp_server(pages={}, token_status=500, token_body={"error": "boom"}) as server:
        source = source_for(server, tmp_path, ramp=ramp)
        with pytest.raises(RampApiError):
            source.load()


def test_bad_credentials_are_reported(tmp_path):
    with fake_ramp_server(pages=default_pages()) as server:
        client = RampClient(base_url=server.url, client_id="wrong", client_secret="wrong",
                            timeout=5.0, retries=0)
        source = RampPolicySource(config_dir=CONFIG_DIR, client=client, cache_path=tmp_path / "c.json")
        rules = source.load()
    assert any("取得できませんでした" in w for w in source.warnings)
    assert rules.category_monthly == ConfigPolicySource(CONFIG_DIR).load().category_monthly
