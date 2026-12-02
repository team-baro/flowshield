from decimal import Decimal

from test_v3_engine import acc, engine, frame, plan  # noqa: F401 - reuse isolated engine fixture

from flowshield.v3_engine import audit_hash, evidence


def test_fill_evidence_reproduces_balances_hashes_and_recheck(engine):
    frames = [frame(i, liquidity=".4") for i in range(1, 6)]
    for f in frames:
        engine.ingest("test", f)
    p = plan(engine)
    dex, cex = p["dex_fill"], p["fills"]
    assert p["state"] == "COMPLETED" and len(cex) == 3
    settings = engine.snapshot("test")["settings"]
    assert all(item["config_hash"] == audit_hash(settings) for item in [p, dex, *cex])
    assert dex["book"]["book_hash"] == evidence(frames[1])["book_hash"]
    assert dex["balances_after"] == cex[0]["balances_before"]
    for previous, current in zip(cex, cex[1:]):
        assert previous["balances_after"] == current["balances_before"]
    assert cex[-1]["balances_after"] == acc(engine)["balances"]
    assert Decimal(dex["balances_after"]["dex_quote"]) - Decimal(dex["balances_before"]["dex_quote"]) == (
        Decimal(dex["cash_delta"]) - Decimal(dex["gas"]))
    for fill, book in zip(cex, frames[2:], strict=True):
        assert Decimal(fill["balances_after"]["cex_base"]) - Decimal(fill["balances_before"]["cex_base"]) == -Decimal(fill["quantity"])
        assert fill["book"]["book_hash"] == audit_hash({"bids": book["bids"], "asks": book["asks"]})
    assert evidence(frames[-1] | {"bids": [["99.99", "0.401"]]})["book_hash"] != cex[-1]["book"]["book_hash"]
    assert evidence(p["recheck"])["book_hash"] == dex["book"]["book_hash"]
