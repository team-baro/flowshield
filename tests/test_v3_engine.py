from decimal import Decimal as D

import pytest

from flowshield.v3_engine import V3Engine
from flowshield.v3_selector import local_selection


def frame(i, *, asset="ETH", dex=96, fingerprint=None, ms=None, liquidity=5, **extra):
    t = 100000 + i * 1000 if ms is None else ms
    quotes = []
    for n in (25, 50, 100):
        q = D(n) / 100
        quotes.append(
            dict(
                quantity=str(q),
                notional=str(n),
                dex_buy=str(q * dex),
                dex_sell=str(q * (dex - 1)),
                cex_buy=str(q * D("100.01")),
                cex_sell=str(q * D("99.99")),
            )
        )
    return dict(
        schema="flowshield.market.v3",
        source="fixture",
        asset=asset,
        recorded_ms=t,
        book_ms=t - 5,
        received_ms=t - 1,
        block_ms=t - 200,
        block=i,
        block_hash=f"hash{i}",
        fingerprint=fingerprint or f"state{i}",
        sequence=str(i),
        bids=[["99.99", str(liquidity)]],
        asks=[["100.01", str(liquidity)]],
        quotes=quotes,
        error=None,
        raw={},
        **extra,
    )


def acc(engine, policy="fixed_100", delay=0):
    snap = engine.snapshot("test")
    return next(a for a in snap["accounts"] if a["id"] == f"ETH/{policy}/{delay}")


def plan(engine, policy="fixed_100", delay=0):
    return next(p for p in engine.snapshot("test")["plans"] if p["account"] == f"ETH/{policy}/{delay}")


@pytest.fixture
def engine(tmp_path, monkeypatch):
    monkeypatch.delenv("FLOWSHIELD_LLM_URL", raising=False)
    monkeypatch.delenv("FLOWSHIELD_LLM_MODEL", raising=False)
    e = V3Engine(tmp_path / "ledger.db")
    e.create("test", source="fixture")
    return e


def test_recheck_requires_new_block_and_book_then_hedges_actual_fill(engine):
    engine.ingest("test", frame(1))
    assert plan(engine)["state"] == "RECHECK"
    second = frame(2)
    second["book_ms"] = 100990
    engine.ingest("test", second)
    assert plan(engine)["state"] == "RECHECK"
    engine.ingest("test", frame(3))
    p = plan(engine)
    assert p["state"] == "CEX_HEDGE_PENDING" and p["residual"] == "1"
    engine.ingest("test", frame(4, dex=115))
    p = plan(engine)
    assert p["state"] == "COMPLETED"
    a = acc(engine)
    balances = {k: D(v) for k, v in a["balances"].items()}
    assert balances["dex_base"] + balances["cex_base"] == 5
    assert balances["dex_quote"] + balances["cex_quote"] - 500 == D(p["settled_pnl"])
    assert D(p["net_after_reserve"]) == D(p["settled_pnl"]) - D(".05")
    assert acc(engine, delay=2)["completed"] == 0
    assert acc(engine, delay=5)["completed"] == 0


def test_partial_hedge_restart_no_duplicate_fills_and_same_pool_suppression(engine):
    engine.ingest("test", frame(1))
    engine.ingest("test", frame(2, fingerprint="unchanged"))
    engine.ingest("test", frame(3, liquidity=".3"))
    assert D(plan(engine)["residual"]) == D(".7")
    restarted = V3Engine(engine.path)
    assert not restarted.ingest("test", frame(3, liquidity=".3"))
    restarted.ingest("test", frame(4))
    assert len(plan(engine)["fills"]) == 2
    restarted.ingest("test", frame(5, fingerprint="unchanged"))
    assert acc(engine)["open_plan"] is None


def test_quote_deteriorates_while_selector_waits(engine):
    engine.ingest("test", frame(1))
    engine.ingest("test", frame(2, dex=100))
    assert plan(engine)["state"] == "REJECTED"
    assert acc(engine)["balances"]["dex_quote"] == "250.00000000000000000000"


def test_faults_and_unknown_outcomes(engine):
    engine.ingest("test", frame(1))
    engine.ingest("test", frame(2, fault="dex_unknown"))
    assert plan(engine)["state"] == "RECONCILING"
    engine.ingest("test", frame(34))
    assert plan(engine)["state"] == "PAUSED_UNRESOLVED"
    restarted = V3Engine(engine.path)
    restarted.ingest("test", frame(35, resolution="dex_revert"))
    assert plan(restarted)["state"] == "REJECTED"
    assert acc(restarted)["completed"] == 0 and D(acc(restarted)["settled_pnl"]) == -D(".01")
    assert plan(restarted)["fills"] == []


def test_hedge_after_unknown_order_requires_explicit_resolution(engine):
    engine.ingest("test", frame(1))
    engine.ingest("test", frame(2))
    engine.ingest("test", frame(3, fault="hedge_unknown"))
    engine.ingest("test", frame(4))
    assert plan(engine)["state"] == "RECONCILING"
    engine.ingest("test", frame(5, resolution="hedge_unfilled"))
    assert plan(engine)["state"] == "COMPLETED"


def test_book_update_time_controls_hedging_even_on_invalid_dex_frame(engine):
    engine.ingest("test", frame(1))
    engine.ingest("test", frame(2))
    stale = frame(3)
    stale["book_ms"] = 102000
    fresh = frame(4)
    later = frame(5)
    engine.ingest(
        "test",
        dict(
            schema="flowshield.market.v3",
            asset="ETH",
            recorded_ms=136000,
            raw={},
            error="DEX_UNAVAILABLE",
            book_updates=[stale, fresh, later],
        ),
    )
    assert plan(engine)["fills"][0]["book"]["sequence"] == "4"
    assert plan(engine, delay=2)["fills"][0]["book"]["sequence"] == "5"
    assert plan(engine, delay=5)["state"] == "PAUSED_UNRESOLVED"


def test_price_stop_immediately_unwinds_and_pauses(engine):
    engine.ingest("test", frame(1))
    engine.ingest("test", frame(2))
    bad = frame(3)
    bad["bids"] = [["90", "10"]]
    engine.ingest("test", bad)
    assert plan(engine, delay=5)["state"] == "COMPLETED"
    assert plan(engine, delay=5)["stop_loss"]
    assert acc(engine, delay=5)["paused"]


def test_local_model_only_learns_from_prior_settlement(engine):
    for i in range(1, 5):
        engine.ingest("test", frame(i))
    a = acc(engine, "ai_ladder")
    assert a["open_plan"] is not None
    p = plan(engine, "ai_ladder")
    assert p["selection"]["model"] == "local-hedge-shortfall-v1"
    assert p["selection"]["training_count"] == 1
    assert local_selection([], {})["id"] == "WAIT"


def test_invalid_model_selection_and_config_gate(engine):
    engine.selector = lambda options: {"id": "untrusted-order", "latency_ms": 0}
    engine.ingest("test", frame(1))
    assert acc(engine, "ai_ladder")["open_plan"] is None
    engine.configure("test", {"assets": ["BTC"]}, expected_version=1)
    with pytest.raises(ValueError):
        engine.configure("test", {"max_notional": 25}, expected_version=1)
    engine.ingest("test", frame(2))
    assert plan(engine)["reason"] == "SETTINGS_CHANGED"
    engine.ingest("test", frame(3, asset="BTC"))
    assert any(a["open_plan"] for a in engine.snapshot("test")["accounts"] if a["asset"] == "BTC")
    engine.finish("test")
    with pytest.raises(ValueError):
        engine.ingest("test", frame(4))


def test_open_pnl_marks_residual_at_depth_and_omits_uncertain_exposure(engine):
    engine.ingest("test", frame(1))
    engine.ingest("test", frame(2))
    a = acc(engine)
    assert D(a["open_mark_pnl"]) > 0 and a["settled_pnl"] == "0"
    engine.ingest("test", frame(3, liquidity=".2"))
    assert acc(engine)["open_mark_pnl"] is None
    engine.ingest("test", frame(4))
    assert acc(engine)["open_mark_pnl"] == "0"
    assert D(acc(engine)["settled_pnl"]) > 0


def test_live_window_cutoff_and_atomic_handoff(tmp_path):
    engine = V3Engine(tmp_path / "paper.db")
    engine.create("first", mode="PAPER", source="live")
    engine.configure("first", {"cooldown_seconds": 12}, 1)
    initial = frame(1)
    initial["raw"]["base_quantities"] = [".25", ".5", "1"]
    engine.ingest("first", initial)
    engine.ingest("first", frame(2, fingerprint="consumed"))
    engine.ingest("first", frame(2, asset="BTC"))
    engine.finish("first")
    before = engine.snapshot("first")
    assert before["status"] == "COMPLETE" and before["exposure_status"] == "SUSPENDED"
    assert before["open_plan_count"] > 0
    assert all(p["state"] == "PAUSED_UNRESOLVED" for p in before["plans"] if p["asset"] == "ETH")
    assert all(p["state"] == "REJECTED" for p in before["plans"] if p["asset"] == "BTC")
    engine.finish("first")
    assert engine.snapshot("first") == before
    assert engine.continue_paper("second", "first") == "RUNNING"
    assert engine.continue_paper("second", "first") == "RUNNING"
    with pytest.raises(ValueError):
        engine.continue_paper("fork", "first")
    after = engine.snapshot("second")
    assert after["continued_from"] == "first"
    assert after["settings"] == before["settings"] and after["version"] == 2
    assert after["accounts"] == before["accounts"] and after["exposure_status"] == "SUSPENDED"
    assert not engine.ingest("second", frame(2))
    with engine.connection() as db:
        for table in ("v3_ladders", "v3_spent"):
            assert db.execute(f"SELECT count(*) FROM {table} WHERE session='second'").fetchone()[0] > 0
    assert engine.snapshot("first") == before


def test_open_recheck_expires_without_exposure(tmp_path):
    e = V3Engine(tmp_path / "paper.db")
    e.create("live", mode="PAPER", source="live")
    e.ingest("live", frame(1))
    assert e.snapshot("live")["open_plan_count"] > 0
    with pytest.raises(ValueError):
        e.continue_paper("premature", "live")
    e.finish("live")
    snap = e.snapshot("live")
    assert snap["open_plan_count"] == 0 and snap["exposure_status"] == "CLEAR"
    assert all(a["settled_pnl"] == "0" and not a["paused"] for a in snap["accounts"])


def test_winding_down_settles_existing_order_without_fresh_entry(tmp_path):
    e = V3Engine(tmp_path / "ledger.db")
    e.create("live", mode="PAPER", source="live")
    e.ingest("live", frame(1))
    e.ingest("live", frame(2))
    with e.connection() as db:
        db.execute("INSERT INTO v3_entry_cutoffs VALUES('live', ?)", (frame(3)["recorded_ms"],))
    e.ingest("live", frame(3))
    e.ingest("live", frame(4))
    s = e.snapshot("live")
    a = next(a for a in s["accounts"] if a["id"] == "ETH/fixed_100/0")
    assert a["completed"] == 1 and a["open_plan"] is None
    assert any(event["reason"] == "COLLECTION_ENDING" for event in s["events"])


def test_rollover_resumes_sealed_lineage(tmp_path, monkeypatch):
    from flowshield import v3_runner

    engine = V3Engine(tmp_path / "series.sqlite3")
    class Done(BaseException):
        pass

    calls = []
    def collect(e, name, seconds, interval, parent, budget):
        budget()
        calls.append((name, parent))
        if len(calls) > 2:
            raise Done
        if parent:
            e.continue_paper(name, parent)
        else:
            e.create(name, mode="PAPER", source="live")
        e.finish(name)
    monkeypatch.setattr(v3_runner, "paper_run", collect)
    with pytest.raises(Done):
        v3_runner.rolling_paper(engine, "production", 120, 5, 64)
    assert calls == [
        ("production-00000001", None), ("production-00000002", "production-00000001"),
        ("production-00000003", "production-00000002")
    ]
