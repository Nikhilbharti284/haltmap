from __future__ import annotations
import json
import sqlite3
import time
from datetime import datetime, timezone
from pathlib import Path
from dotenv import load_dotenv
from haltmap.coingecko import CoinGeckoAnalystClient
from haltmap.solana_decode import SolanaVerifier

SPYX_MINT = "XsoCS1TfEyfFhfvj8EtZ528L3CaKBDBRqRapnBbDF2W"
STONK_SPYX_POOL = "7a8xxAJBELDo6P9dikSYctdw6ce8F4mWr3ahcAD8Ao49"
SOL_USDC_CONTROL = "3ucNos4NbumPLZNWztqGHNFFgkHeRMBQAVemeeomsUxv"
PUMPSWAP_UNSUPPORTED = "6ULhXcGMA1azMPX3iTC7Vw6UsC4nsXRDd3dPQeAVxTQe"

def _parse_iso_ts(val: str | None) -> int:
    if not val:
        return 0
    return int(datetime.fromisoformat(val.replace("Z", "+00:00")).timestamp())

def collect_snapshot(db_path: str = "data/haltmap.db", out_json: str = "docs/snapshot.json") -> dict:
    load_dotenv()
    cg = CoinGeckoAnalystClient()
    sol = SolanaVerifier()
    captured_at = int(time.time())

    # 1. Discover indirect stock-quoted pools via Analyst Megafilter
    mega = cg.megafilter_rwa_stock(page=1)
    mega_pools = mega.get("data", [])

    # 2. Discover direct SPYx markets via token pools
    spyx_pools = cg.token_pools(SPYX_MINT, page=1).get("data", [])
    direct_spyx_pool = None
    for p in spyx_pools:
        addr = p["attributes"]["address"]
        if addr != STONK_SPYX_POOL:
            direct_spyx_pool = addr
            break
    if not direct_spyx_pool and spyx_pools:
        direct_spyx_pool = spyx_pools[0]["attributes"]["address"]

    watchlist = [
        {"pool_address": direct_spyx_pool, "desk_role": "Direct Stock Reference Venue (SPYx)"},
        {"pool_address": STONK_SPYX_POOL, "desk_role": "Indirect Quote-Side Market ($STONK/SPYx)"},
        {"pool_address": PUMPSWAP_UNSUPPORTED, "desk_role": "Unsupported DEX Program Check (PumpSwap)"},
        {"pool_address": SOL_USDC_CONTROL, "desk_role": "Unrelated Control Market (SOL/USDC)"},
    ]
    pool_addrs = [w["pool_address"] for w in watchlist]

    # 3. Verify all pools + SPYx Token-2022 mint on Solana Mainnet RPC
    rpc_slot, verified_pools = sol.verify_pools(pool_addrs)
    mint_state = sol.inspect_token_2022_mint(SPYX_MINT)

    # 4. Pull multi-pool metadata, 1-second OHLCV, and trades/range (with anomalous visible)
    multi = {p["attributes"]["address"]: p for p in cg.pools_multi(pool_addrs).get("data", [])}
    window_start = captured_at - 3600

    markets = []
    for item in watchlist:
        addr = item["pool_address"]
        pdata = multi.get(addr, {})
        attrs = pdata.get("attributes", {})
        rels = pdata.get("relationships", {})
        base_id = ((rels.get("base_token") or {}).get("data") or {}).get("id", "")
        quote_id = ((rels.get("quote_token") or {}).get("data") or {}).get("id", "")
        base_mint = base_id.replace("solana_", "") if base_id else None
        quote_mint = quote_id.replace("solana_", "") if quote_id else None

        ohlcv_raw = cg.ohlcv_second(addr, limit=25).get("data", {}).get("attributes", {}).get("ohlcv_list", [])
        trades_raw = cg.trades_range(addr, window_start, captured_at).get("data", [])
        trades = []
        for t in trades_raw:
            ta = t.get("attributes", {})
            trades.append({
                "tx_hash": ta.get("tx_hash"),
                "ts": _parse_iso_ts(ta.get("block_timestamp")),
                "kind": ta.get("kind"),
                "volume_usd": float(ta.get("volume_in_usd") or 0.0),
                "is_anomalous": bool(ta.get("is_anomalous", False)),
            })

        markets.append({
            "pool_address": addr,
            "pair_name": attrs.get("name", addr[:8]),
            "desk_role": item["desk_role"],
            "reserve_usd": float(attrs.get("reserve_in_usd") or 0.0),
            "volume_24h_usd": float((attrs.get("volume_usd") or {}).get("h24") or 0.0),
            "base_price_usd": float(attrs.get("base_token_price_usd") or 0.0),
            "cg_base_mint": base_mint,
            "cg_quote_mint": quote_mint,
            "rpc_verification": verified_pools[addr],
            "ohlcv_1s_count": len(ohlcv_raw),
            "latest_candle_ts": int(ohlcv_raw[0][0]) if ohlcv_raw else None,
            "trades": trades,
        })

    # Rehearsal activation placed at captured_at - 1800 so slider walks Pre-Window -> Hold -> Post-Activation using REAL captured trades
    rehearsal_activation_ts = captured_at - 1800
    snapshot = {
        "captured_at": captured_at,
        "captured_at_iso": datetime.fromtimestamp(captured_at, tz=timezone.utc).isoformat(),
        "rpc_slot": rpc_slot,
        "mode_label": "LIVE MAINNET SNAPSHOT — DESK REHEARSAL (Real Solana RPC + CoinGecko Analyst Data)",
        "megafilter_rwa_stock_count": len(mega_pools),
        "event": {
            "event_id": "spyx-multiplier-rehearsal-01",
            "symbol": "SPYx",
            "target_mint": SPYX_MINT,
            "activation_ts": rehearsal_activation_ts,
            "onchain_recorded_multiplier": mint_state.get("multiplier"),
            "onchain_recorded_new_multiplier": mint_state.get("new_multiplier"),
            "onchain_recorded_effective_ts": mint_state.get("new_multiplier_effective_ts"),
            "onchain_paused": mint_state.get("onchain_paused", False),
            "pause_authority": mint_state.get("pause_authority"),
            "reference_pool": direct_spyx_pool,
            "source_note": "Onchain Token-2022 scaledUiAmountConfig & pausableConfig verified on Solana mainnet; rehearsal hold window aligned to live captured trade timeline.",
        },
        "markets": markets,
        "attribution": "Powered by CoinGecko API (Analyst Plan) + Solana Mainnet RPC",
    }

    Path(db_path).parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path)
    conn.execute("CREATE TABLE IF NOT EXISTS snapshots (captured_at INTEGER PRIMARY KEY, rpc_slot INTEGER, payload_json TEXT)")
    conn.execute("INSERT OR REPLACE INTO snapshots VALUES (?, ?, ?)", (captured_at, rpc_slot, json.dumps(snapshot)))
    conn.commit()
    conn.close()

    Path(out_json).parent.mkdir(parents=True, exist_ok=True)
    Path(out_json).write_text(json.dumps(snapshot, indent=2))
    return snapshot

if __name__ == "__main__":
    snap = collect_snapshot()
    print(f"Captured snapshot at {snap['captured_at_iso']} | RPC slot {snap['rpc_slot']} | rwa_stock pools={snap['megafilter_rwa_stock_count']}")
    for m in snap["markets"]:
        print(f"  - {m['pair_name']} | role={m['desk_role']} | supported={m['rpc_verification']['program_supported']} | trades={len(m['trades'])} | 1s_candles={m['ohlcv_1s_count']}")
