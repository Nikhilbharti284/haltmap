from __future__ import annotations
from typing import Any

DEFAULT_POLICY = {
    "pre_hold_sec": 900,       # 15 min before activation
    "post_hold_sec": 900,      # 15 min after activation
    "min_clean_trades": 2,     # Non-anomalous post-activation trades required
    "max_obs_age_sec": 600,    # Max 10 min staleness for fresh reopening evidence
    "min_reserve_usd": 10000,  # Minimum pool liquidity for auto-resume
}

def evaluate_market(
    market: dict[str, Any],
    event: dict[str, Any],
    eval_ts: int,
    ref_fresh: bool,
    policy: dict[str, Any] | None = None,
) -> dict[str, Any]:
    pol = {**DEFAULT_POLICY, **(policy or {})}
    target_mint = event["target_mint"]
    event_ts = int(event["activation_ts"])
    win_start = event_ts - int(pol["pre_hold_sec"])
    win_end = event_ts + int(pol["post_hold_sec"])

    rpc = market["rpc_verification"]
    onchain_paused = bool(event.get("onchain_paused", False))
    reasons: list[str] = []

    # 1. Unsupported pool program -> always REVIEW
    if not rpc.get("program_supported"):
        return {
            "pool_address": market["pool_address"],
            "pair_name": market["pair_name"],
            "desk_role": market["desk_role"],
            "exposure_type": "UNVERIFIED_PROGRAM",
            "decision": "REVIEW",
            "onchain_paused": onchain_paused,
            "reasons": ["UNSUPPORTED_POOL_PROGRAM", "MANUAL_MINT_VERIFICATION_REQUIRED"],
            "evidence_summary": f"Program {rpc.get('program_owner')} is outside supported Raydium CLMM/CPMM decoders.",
        }

    # 2. Verify exposure directly from decoded onchain mints
    m0, m1 = rpc.get("mint_0"), rpc.get("mint_1")
    has_target = target_mint in (m0, m1)
    if not has_target:
        return {
            "pool_address": market["pool_address"],
            "pair_name": market["pair_name"],
            "desk_role": market["desk_role"],
            "exposure_type": "NONE",
            "decision": "KEEP_QUOTING",
            "onchain_paused": False,
            "reasons": ["NO_ONCHAIN_MINT_MATCH"],
            "evidence_summary": f"Decoded pool mints ({(m0 or '')[:6]}..., {(m1 or '')[:6]}...) do not match {event['symbol']}.",
        }

    # Determine direct vs indirect quote-side exposure
    cg_quote = market.get("cg_quote_mint")
    exposure_type = "INDIRECT_QUOTE_EXPOSURE" if cg_quote == target_mint else "DIRECT_STOCK_EXPOSURE"

    # 3. Check if Token-2022 mint itself is paused onchain
    if onchain_paused:
        return {
            "pool_address": market["pool_address"],
            "pair_name": market["pair_name"],
            "desk_role": market["desk_role"],
            "exposure_type": exposure_type,
            "decision": "HOLD_QUOTES",
            "onchain_paused": True,
            "reasons": ["ONCHAIN_TOKEN2022_PAUSED", exposure_type],
            "evidence_summary": "Token-2022 pausableConfig.paused is True on Solana.",
        }

    # 4. Timeline evaluation
    if eval_ts < win_start:
        return {
            "pool_address": market["pool_address"],
            "pair_name": market["pair_name"],
            "desk_role": market["desk_role"],
            "exposure_type": exposure_type,
            "decision": "KEEP_QUOTING",
            "onchain_paused": onchain_paused,
            "reasons": ["PRE_WINDOW_ACTIVE", f"SCHEDULED_HOLD_IN_{win_start - eval_ts}S", exposure_type],
            "evidence_summary": f"Matched {event['symbol']} onchain. Scheduled desk hold begins in {(win_start - eval_ts)//60} min.",
        }

    if win_start <= eval_ts <= win_end:
        return {
            "pool_address": market["pool_address"],
            "pair_name": market["pair_name"],
            "desk_role": market["desk_role"],
            "exposure_type": exposure_type,
            "decision": "HOLD_QUOTES",
            "onchain_paused": onchain_paused,
            "reasons": ["INSIDE_DESK_CORPORATE_ACTION_WINDOW", exposure_type],
            "evidence_summary": f"Hold this desk's quotes. Verified {event['symbol']} mint inside pool at RPC slot {rpc.get('rpc_slot')}.",
        }

    # 5. Post-window reopening evidence gate
    trades = market.get("trades", [])
    clean_post = [t for t in trades if (not t.get("is_anomalous")) and event_ts <= t["ts"] <= eval_ts]
    anomalous_post = [t for t in trades if t.get("is_anomalous") and event_ts <= t["ts"] <= eval_ts]
    latest_clean_ts = max((t["ts"] for t in clean_post), default=None)
    obs_age = (eval_ts - latest_clean_ts) if latest_clean_ts is not None else None
    reserve_usd = float(market.get("reserve_usd") or 0.0)

    if len(clean_post) < int(pol["min_clean_trades"]):
        reasons.append("INSUFFICIENT_POST_ACTIVATION_CLEAN_TRADES")
    if anomalous_post:
        reasons.append(f"ANOMALOUS_PRINTS_EXCLUDED_{len(anomalous_post)}")
    if obs_age is None or obs_age > int(pol["max_obs_age_sec"]):
        reasons.append("STALE_OR_MISSING_FRESH_OBSERVATION")
    if reserve_usd < float(pol["min_reserve_usd"]):
        reasons.append("BELOW_MIN_LIQUIDITY_THRESHOLD")
    if not ref_fresh:
        reasons.append("REFERENCE_VENUE_NOT_FRESH")

    blocking = [r for r in reasons if not r.startswith("ANOMALOUS_PRINTS_EXCLUDED")]
    if not blocking:
        return {
            "pool_address": market["pool_address"],
            "pair_name": market["pair_name"],
            "desk_role": market["desk_role"],
            "exposure_type": exposure_type,
            "decision": "READY_TO_RESUME",
            "onchain_paused": onchain_paused,
            "reasons": ["REOPENING_EVIDENCE_SATISFIED", exposure_type] + reasons,
            "evidence_summary": f"{len(clean_post)} clean post-activation prints; latest {obs_age}s ago; reference venue fresh.",
        }

    return {
        "pool_address": market["pool_address"],
        "pair_name": market["pair_name"],
        "desk_role": market["desk_role"],
        "exposure_type": exposure_type,
        "decision": "REVIEW",
        "onchain_paused": onchain_paused,
        "reasons": blocking + [exposure_type],
        "evidence_summary": f"Only {len(clean_post)} clean post-activation prints ({len(anomalous_post)} anomalous excluded); obs age={obs_age}s.",
    }
