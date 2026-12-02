import json
from dataclasses import asdict
from pathlib import Path
from types import SimpleNamespace

import pytest

from flowshield.cli import replay
from flowshield.demo import sample
from flowshield.ledger import Ledger
from flowshield.market import Observation, historical_quality, timing_error


def clocks(gate=97000, generated=99000, updated=98000, block=94):
    return {"book": {"current": generated, "update": updated}, "block": {"timestamp": hex(block)},
            "gate_received_ms": gate, "dex_received_ms": 100000}


@pytest.mark.parametrize(("raw", "expected"), [
    (clocks(), None),
    (clocks(gate=96999), "CROSS_VENUE_SKEW"),
    (clocks(block=93), "BLOCK_TO_SOURCE_SKEW"),
    (clocks(generated=99001), "BLOCK_TO_SOURCE_SKEW"),
    (clocks(block=84), "STALE"),
    (clocks(generated=100001), "FUTURE_TIMESTAMP"),
    ({"book": {}}, "MISSING_SOURCE_TIMESTAMPS"),
])
def test_historical_timing_boundaries_and_source_clocks(raw, expected):
    observation = Observation(100000, raw=raw)
    assert historical_quality(observation).error == expected and observation.error is None
    if expected in ("CROSS_VENUE_SKEW", "BLOCK_TO_SOURCE_SKEW"):
        assert timing_error(raw, 100000) is None


def test_default_replay_preserves_legacy_fixtures_and_strict_rejects_missing_evidence(tmp_path):
    path = tmp_path / "capture.jsonl"
    obs = next(iter(sample()))
    original = json.dumps(asdict(obs), default=str) + "\n"
    path.write_text(original)
    db = Ledger(tmp_path / "test.db")
    args = SimpleNamespace(config=Path("config/paper-v0.2.yaml"), file=path, session="as-recorded")
    replay(args, db)
    assert db.export("as-recorded")["observations"][0]["payload"]["error"] == obs.error
    args.session, args.quality_profile = "strict", "historical-regression"
    replay(args, db)
    bundle = db.export("strict")
    assert bundle["session"]["market"]["quality_profile"] == "historical-regression"
    assert bundle["observations"][0]["payload"]["error"] == "MISSING_SOURCE_TIMESTAMPS"
    assert path.read_text() == original
