import json
from pathlib import Path
from haltmap.engine import evaluate_market

def _sample_event(activation_ts=10000, onchain_paused=False):
    return {
        "event_id": "spyx-test",
        "symbol": "SPYx",
        "target_mint": "MINT_SPYX",
        "activation_ts": activation_ts,
        "onchain_paused": onchain_paused,
    }

def _sample_market(m0="MINT_SPYX", m1="MINT_STONK", cg_quote="MINT_SPYX", supported=True, trades=None, reserve=500000):
    return {
        "pool_address": "POOL_1",
        "pair_name": "STONK / SPYx",
        "desk_role": "Indirect Quote-Side Market",
        "reserve_usd": reserve,
        "cg_quote_mint": cg_quote,
        "rpc_verification": {
            "program_supported": supported,
            "program_owner": "CAMMCzo5YL8w4VFF8KVHrK22GGUsp5VTaW7grrKgrWqK" if supported else "pAMMBay6oceH9fJKBRHGP5D4bD4sWpmSwMn52FMfXEA",
            "mint_0": m0 if supported else None,
            "mint_1": m1 if supported else None,
            "rpc_slot": 477298492,
        },
        "trades": trades or [],
    }

def test_exact_window_boundaries():
    ev = _sample_event(10000)
    m = _sample_market()
    assert evaluate_market(m, ev, 9099, True)["decision"] == "KEEP_QUOTING"
    assert evaluate_market(m, ev, 9100, True)["decision"] == "HOLD_QUOTES"
    assert evaluate_market(m, ev, 10900, True)["decision"] == "HOLD_QUOTES"
    assert evaluate_market(m, ev, 10900, True)["exposure_type"] == "INDIRECT_QUOTE_EXPOSURE"

def test_reversed_pair_orientation_detected():
    ev = _sample_event(10000)
    # SPYx is mint_1 onchain and base on CoinGecko
    m = _sample_market(m0="MINT_USDC", m1="MINT_SPYX", cg_quote="MINT_USDC")
    res = evaluate_market(m, ev, 10000, True)
    assert res["decision"] == "HOLD_QUOTES"
    assert res["exposure_type"] == "DIRECT_STOCK_EXPOSURE"

def test_unrelated_control_stays_open():
    ev = _sample_event(10000)
    m = _sample_market(m0="MINT_SOL", m1="MINT_USDC", cg_quote="MINT_USDC")
    res = evaluate_market(m, ev, 10000, True)
    assert res["decision"] == "KEEP_QUOTING"
    assert res["exposure_type"] == "NONE"

def test_unsupported_pool_goes_to_review():
    ev = _sample_event(10000)
    m = _sample_market(supported=False)
    res = evaluate_market(m, ev, 10000, True)
    assert res["decision"] == "REVIEW"
    assert "UNSUPPORTED_POOL_PROGRAM" in res["reasons"]

def test_anomalous_and_stale_trades_block_auto_resume():
    ev = _sample_event(10000)
    # Only anomalous trades post-activation -> must stay REVIEW
    m_anom = _sample_market(trades=[{"ts": 10800, "is_anomalous": True}, {"ts": 10850, "is_anomalous": True}])
    res_anom = evaluate_market(m_anom, ev, 11000, True)
    assert res_anom["decision"] == "REVIEW"
    assert "INSUFFICIENT_POST_ACTIVATION_CLEAN_TRADES" in res_anom["reasons"]

    # Fresh clean trades post-activation -> READY_TO_RESUME
    m_clean = _sample_market(trades=[{"ts": 10800, "is_anomalous": False}, {"ts": 10950, "is_anomalous": False}])
    res_clean = evaluate_market(m_clean, ev, 11000, True)
    assert res_clean["decision"] == "READY_TO_RESUME"

def test_captured_mainnet_snapshot_replays_cleanly():
    snap = json.loads(Path("docs/snapshot.json").read_text())
    ev = snap["event"]
    eval_ts = ev["activation_ts"]
    decisions = {m["pair_name"]: evaluate_market(m, ev, eval_ts, True)["decision"] for m in snap["markets"]}
    assert decisions["SPYx / USDC"] == "HOLD_QUOTES"
    assert decisions["STONK / SPYx"] == "HOLD_QUOTES"
    assert decisions["FSD / TSLAx"] == "REVIEW"
    assert decisions["SOL / USDC"] == "KEEP_QUOTING"
