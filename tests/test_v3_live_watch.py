from dataclasses import replace
from decimal import Decimal
from types import SimpleNamespace

import pytest
from test_dex_execution import local_anvil  # noqa: F401 - pytest shared local fixture
from test_v3_live import config, plan

from flowshield.market import now_ms
from flowshield.v3_live import (
    available_loss,
    execution_id,
    locked_journal,
    main,
    reserve,
    save,
    signal_limits,
)
from flowshield.v3_live_venues import VenueError
from flowshield.v3_live_watch import supervise


class Clock:
    def __init__(self):
        self.seconds = 0

    def wall(self):
        return 1750000000000 + int(self.seconds * 1000)

    def monotonic(self):
        return self.seconds

    def sleep(self, seconds):
        self.seconds += seconds


def window(tmp):
    paper = tmp / "paper.db"
    paper.touch()
    return SimpleNamespace(
        paper_db=paper,
        session="ETH-live",
        watch_id="window1",
        duration_seconds=10,
        max_new_plans=2,
        confirm_funded=True,
    )


def fail(*args):
    pytest.fail("Unexpected observation or side effect")


def run(db, cfg, args, clock, read=fail, dispatch=fail, recover=fail, **kwargs):
    return supervise(
        db,
        cfg,
        args,
        lambda req: execution_id(cfg, req),
        read,
        dispatch,
        recover,
        lambda p: save(db, p, "ABORTED", "RESTART_BEFORE_SIGNED_HASH"),
        clock=clock.wall,
        monotonic=clock.monotonic,
        sleep=clock.sleep,
        **kwargs,
    )


def signal(args, name):
    return dict(paper_plan=name, session=args.session)


def candidate(cfg, req, sig):
    return plan(cfg, now_ms()) | dict(id=execution_id(cfg, req), selected_candidate=sig)


def test_watch_confirmation_precedes_all_sources_and_signers(tmp_path):
    args, cfg = window(tmp_path), config(tmp_path)
    with pytest.raises(SystemExit) as ex:
        main(
            [
                "--config",
                str(tmp_path / "missing"),
                "watch",
                "--paper-db",
                str(args.paper_db),
                "--session",
                args.session,
                "--watch-id",
                args.watch_id,
                "--duration-seconds",
                "10",
                "--max-new-plans",
                "2",
            ]
        )
    assert ex.value.code == 2
    args.confirm_funded = False
    with locked_journal(cfg.journal) as db:
        with pytest.raises(VenueError, match="EXPLICIT_FUNDED"):
            run(db, cfg, args, Clock())
        assert db.execute("SELECT COUNT(*) FROM sqlite_master WHERE name='live_watch'").fetchone() == (0,)


def test_repeated_signals_and_restart_preserve_original_admissions_and_limit(tmp_path):
    args, cfg, clock = window(tmp_path), config(tmp_path), Clock()
    sent, recovered = [], []
    signals = iter(signal(args, name) for name in ("first", "first", "second"))
    with locked_journal(cfg.journal) as db:

        def submit(req, sig, guard):
            guard()
            sent.append(req)
            save(db, candidate(cfg, req, sig), "DEX_PENDING", "SIGNED_HASH_RESERVED")
            if len(sent) == 1:
                raise TimeoutError("response lost after broadcast")

        def settle(p):
            recovered.append(p["id"])
            save(db, p, "SETTLED", "confirmed")

        result = run(db, cfg, args, clock, lambda: next(signals), submit, settle)
        assert result["reason"] == "MAX_NEW_PLANS" and result["attempts_used"] == 2
        assert sent == ["ai-first", "ai-second"]
        assert recovered == [execution_id(cfg, req) for req in sent]
        assert run(db, cfg, args, clock) == result
        with pytest.raises(BlockingIOError):
            with locked_journal(cfg.journal):
                fail()
    with locked_journal(cfg.journal) as db:
        assert run(db, cfg, args, clock) == result
        args.max_new_plans += 1
        with pytest.raises(VenueError, match="WATCH_AUTHORIZATION_MISMATCH"):
            run(db, cfg, args, clock)


def test_expiry_is_persistent_and_checked_during_dispatch(tmp_path):
    args, cfg, clock = window(tmp_path), config(tmp_path), Clock()
    with locked_journal(cfg.journal) as db:

        def slow_prepare(req, sig, guard):
            clock.sleep(11)
            guard()
            fail()

        result = run(db, cfg, args, clock, lambda: signal(args, "late"), slow_prepare)
        assert result["reason"] == "WATCH_DEADLINE" and result["attempts_used"] == 1
        assert db.execute("SELECT COUNT(*) FROM live_plan").fetchone() == (0,)
        assert run(db, cfg, args, clock) == result
        with pytest.raises(VenueError, match="WATCH_AUTHORIZATION_MISMATCH"):
            run(db, replace(cfg, max_loss_usdt="20"), args, clock)


def test_crash_and_stop_never_reissue_dex_or_unknown_order(tmp_path):
    args, cfg, clock = window(tmp_path), config(tmp_path), Clock()
    args.max_new_plans = 1
    with locked_journal(cfg.journal) as db:

        def crash(req, sig, guard):
            save(db, candidate(cfg, req, sig), "DEX_PENDING", "SIGNED_HASH_RESERVED")
            raise KeyboardInterrupt

        with pytest.raises(KeyboardInterrupt):
            run(db, cfg, args, clock, lambda: signal(args, "pending"), crash)
    with locked_journal(cfg.journal) as db:

        def unknown(p):
            p["reconciliation_overdue"] = True
            save(db, p, "DEX_PENDING", "RECEIPT_UNKNOWN_NEW_PLANS_BLOCKED")

        result = run(db, cfg, args, clock, recover=unknown)
        assert result["reason"] == "RECEIPT_UNKNOWN_NEW_PLANS_BLOCKED"
        assert result["operator_intent"] == "ai-pending" and result["state"] == "NEEDS_OPERATOR"
        args.watch_id = "other"
        assert run(db, cfg, args, clock)["reason"] == "UNRELATED_UNRESOLVED_LIVE_PLAN"
        args.watch_id = "window1"
        clock.sleep(12)
        result = run(db, cfg, args, clock)
        assert result["reason"] == "WATCH_DEADLINE_WITH_OPEN_INTENT"
        assert result["plan_state"] == "DEX_PENDING"


@pytest.mark.parametrize("stop", ("STOPPED", "PREPARED", "CEX_UNKNOWN"))
def test_stopped_prepared_and_ambiguous_hedge_recovery(tmp_path, stop):
    args, cfg, clock = window(tmp_path), config(tmp_path), Clock()
    args.max_new_plans = 1
    with locked_journal(cfg.journal) as db:

        def create(req, sig, guard):
            p = candidate(cfg, req, sig)
            if stop == "CEX_UNKNOWN":
                p["attempts"] = [dict(client_id="already-submitted")]
            save(db, p, stop, "KNOWN_STATE")
            raise KeyboardInterrupt

        with pytest.raises(KeyboardInterrupt):
            run(db, cfg, args, clock, lambda: signal(args, "s"), create)

        def reconcile_order(p):
            assert p["attempts"] == [{"client_id": "already-submitted"}]
            p["attempts"][-1]["reconciliation_overdue"] = True
            save(db, p, "CEX_UNKNOWN", "ORDER_UNKNOWN_NEW_PLANS_BLOCKED")

        result = run(db, cfg, args, clock, recover=reconcile_order if stop == "CEX_UNKNOWN" else fail)
        if stop == "PREPARED":
            assert result["state"] == "COMPLETE"
            assert db.execute("SELECT state FROM live_plan").fetchone() == ("ABORTED",)
        else:
            assert result["plan_state"] == stop and result["state"] == "NEEDS_OPERATOR"


def test_remaining_loss_and_signal_controls_are_tightened_before_funding(tmp_path):
    cfg = replace(config(tmp_path), cooldown_seconds=1, max_loss_usdt="1.5")
    assert signal_limits(cfg, {"max_loss_usdt": "2", "cooldown_seconds": 0}) == cfg
    strict = signal_limits(cfg, {"max_loss_usdt": ".3", "cooldown_seconds": 3600})
    assert Decimal(strict.max_loss_usdt) == Decimal(".3") and strict.cooldown_seconds == 3600
    with locked_journal(cfg.journal) as db:
        historical = plan(cfg, now_ms()) | dict(id="old", pnl_after_gas_bound="-1.25")
        save(db, historical, "SETTLED", "confirmed")
        db.execute("UPDATE live_plan SET data=json_set(data,'$.updated_ms',?)", (now_ms() - 1100,))
        assert available_loss(db, cfg) == Decimal(".25")
        p = plan(cfg, now_ms())
        reserve(db, p, cfg)
        assert Decimal(p["loss_bound"]) == Decimal(".25")
        with pytest.raises(VenueError, match="DAILY_LOSS_LIMIT"):
            available_loss(db, strict)


def test_cooldown_and_stop_limit_do_not_charge_new_entries(tmp_path):
    args, cfg, clock = window(tmp_path), config(tmp_path), Clock()
    reasons = iter(["OPERATOR_COOLDOWN", "DAILY_LOSS_LIMIT"])
    with locked_journal(cfg.journal) as db:

        def limit(_):
            raise VenueError(next(reasons))

        result = run(db, cfg, args, clock, lambda: signal(args, "blocked"), eligible=limit)
        assert result["reason"] == "DAILY_LOSS_LIMIT" and result["attempts_used"] == 0


@pytest.mark.parametrize("verify", [False, True])
def test_read_only_or_non_matching_preflight_proves_fees_and_inventory(tmp_path, verify):
    from flowshield.v3_live import funded_preflight
    from flowshield.v3_market import SpotRules

    cfg = config(tmp_path)
    frame = dict(
        block=123,
        block_hash="hash",
        fingerprint="fp",
        book_ms=1000,
        recorded_ms=1000,
        received_ms=1000,
        block_ms=1000,
        sequence="1_0",
        asks=[["100", "2"]],
        bids=[["99", "2"]],
        quotes=[
            dict(
                notional="25", quantity="0.25", dex_buy="25", dex_sell="24.9", cex_buy="25", cex_sell="24.75"
            )
        ],
    )
    rules = SpotRules(*map(Decimal, (".001", ".001", "99", "1", "10000")))
    native = [cfg.max_gas_wei]
    dex = SimpleNamespace(
        inventory=lambda tag: ("1", "50"),
        native_balance=lambda tag: native[0],
        _getter=lambda key, _type, tag: 10**18 if key == "maxBaseInput" else cfg.cap_quote_raw,
    )
    sent = []

    class Spot:
        fee_asset = "USDT"
        fee_rate = Decimal(".001")

        def inventory(self, asset, buying):
            return "1", "0"

        def submit(self, attempt, *, test_only):
            assert test_only is True
            sent.append(attempt["side"])

    report = funded_preflight(cfg, dex, Spot(), frame, rules, Decimal(".01"), verify)
    assert report["state"] == "CHECKED" and report["global_spot_identity"] == "MATCHED"
    assert report["directions"]["DEX_BUY"]["inventory_available"]
    assert not report["directions"]["DEX_SELL"]["inventory_available"]
    assert report["directions"]["DEX_BUY"]["order_access"] == ("TEST_ACCEPTED" if verify else "UNCHECKED")
    assert sent == (["SELL", "BUY"] if verify else [])
    native[0] = 0
    assert (
        funded_preflight(cfg, dex, Spot(), frame, rules, Decimal(".01"))["state"] == "INSUFFICIENT_INVENTORY"
    )


def test_global_order_permission_probe_can_only_hit_test_endpoint():
    import httpx

    from flowshield.v3_live_venues import GlobalSpot

    def respond(request):
        assert request.method == "POST" and request.url.path == "/api/v1/spot/orderTest"
        return httpx.Response(200, json={"orderId": "unexpected"})

    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        spot = GlobalSpot(client, "test-key", "test-secret", "123")
        with pytest.raises(VenueError, match="UNRECOGNIZED_GLOBAL_ORDER_TEST"):
            spot.submit(
                dict(symbol="ETHUSDT", side="BUY", quantity=".25", price="100", client_id="test1"),
                test_only=True,
            )


def test_status_can_read_during_exclusive_operator_watch(tmp_path, monkeypatch, capsys):
    import json

    from flowshield.v3_live import Config

    cfg = config(tmp_path)
    monkeypatch.setattr(Config, "load", lambda path: cfg)
    with locked_journal(cfg.journal) as db:
        p = candidate(cfg, "ai-test", {"paper_plan": "test", "session": "paper"})
        save(db, p, "PREPARED", "recorded")
        main(["--config", str(tmp_path / "temp.json"), "status", "--id", "ai-test"])
        assert json.loads(capsys.readouterr().out)["id"] == p["id"]


def test_forge_dry_run_and_rebuilt_deployed_runtime(local_anvil):
    import json
    import subprocess

    def cast(*args):
        return subprocess.check_output(["cast", *args], text=True).strip()

    accounts = json.loads(cast("rpc", "--rpc-url", local_anvil, "eth_accounts"))
    sender, treasury, owner, operator, router, base, quote = accounts[:7]
    for address in (router, base, quote):
        cast("rpc", "--rpc-url", local_anvil, "anvil_setCode", address, "0x00")
    contract = "contracts/FlowShieldExecutor.sol:FlowShieldExecutor"
    params = ["31337", router, base, quote, "3000", treasury, owner, operator, "100", "1000000"]
    before = cast("nonce", "--rpc-url", local_anvil, sender)
    create = [
        "forge",
        "create",
        contract,
        "--rpc-url",
        local_anvil,
        "--chain",
        "31337",
        "--from",
        sender,
        "--unlocked",
    ]
    subprocess.run([*create, "--constructor-args", *params], check=True, capture_output=True)
    assert cast("nonce", "--rpc-url", local_anvil, sender) == before
    output = subprocess.check_output([*create, "--broadcast", "--constructor-args", *params], text=True)
    executor = next(line.split()[-1] for line in output.splitlines() if line.startswith("Deployed to:"))
    runtime = cast("code", "--rpc-url", local_anvil, executor)
    bytecode = subprocess.check_output(["forge", "inspect", contract, "bytecode"], text=True).strip()
    encoded = cast(
        "abi-encode",
        "f(uint256,address,address,address,uint24,address,address,address,uint256,uint256)",
        *params,
    )
    simulated = cast("call", "--rpc-url", local_anvil, "--from", sender, "--create", bytecode + encoded[2:])
    assert cast("keccak", runtime) == cast("keccak", simulated)
