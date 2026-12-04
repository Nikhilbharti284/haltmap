from __future__ import annotations
import base64
import os
from typing import Any
import base58
import httpx

RAYDIUM_CLMM_PROGRAM = "CAMMCzo5YL8w4VFF8KVHrK22GGUsp5VTaW7grrKgrWqK"
RAYDIUM_CPMM_PROGRAM = "CPMMoo8L3F4NbTegBCKVNunggL7H1ZpdTHKxQB5qKP1C"
TOKEN_2022_PROGRAM = "TokenzQdBNbLqP5VEhdkAS6EPFLC1PHnBqCXEpPxuEb"

SUPPORTED_PROGRAMS = {
    RAYDIUM_CLMM_PROGRAM: ("raydium_clmm", 1544, 73, 105),
    RAYDIUM_CPMM_PROGRAM: ("raydium_cpmm", 637, 168, 200),
}

class SolanaVerifier:
    def __init__(self, rpc_url: str | None = None) -> None:
        self.rpc_url = rpc_url or os.getenv("SOLANA_RPC_URL", "https://api.mainnet-beta.solana.com")

    def _rpc(self, method: str, params: list[Any]) -> dict[str, Any]:
        payload = {"jsonrpc": "2.0", "id": 1, "method": method, "params": params}
        with httpx.Client(timeout=25.0) as client:
            resp = client.post(self.rpc_url, json=payload)
            resp.raise_for_status()
            body = resp.json()
        if "error" in body:
            raise RuntimeError(f"Solana RPC error: {body['error']}")
        return body["result"]

    def verify_pools(self, pool_addresses: list[str]) -> tuple[int, dict[str, dict[str, Any]]]:
        res = self._rpc("getMultipleAccounts", [pool_addresses, {"encoding": "base64"}])
        slot = int((res.get("context") or {}).get("slot") or 0)
        out: dict[str, dict[str, Any]] = {}
        for addr, acc in zip(pool_addresses, res.get("value") or []):
            if not acc:
                out[addr] = {
                    "found": False,
                    "program_owner": None,
                    "program_label": "not_found",
                    "program_supported": False,
                    "mint_0": None,
                    "mint_1": None,
                    "data_len": 0,
                    "rpc_slot": slot,
                }
                continue
            owner = acc.get("owner", "")
            raw = base64.b64decode(acc["data"][0])
            spec = SUPPORTED_PROGRAMS.get(owner)
            if spec and len(raw) >= spec[3] + 32:
                label, _, off0, off1 = spec
                m0 = base58.b58encode(raw[off0 : off0 + 32]).decode()
                m1 = base58.b58encode(raw[off1 : off1 + 32]).decode()
                out[addr] = {
                    "found": True,
                    "program_owner": owner,
                    "program_label": label,
                    "program_supported": True,
                    "mint_0": m0,
                    "mint_1": m1,
                    "data_len": len(raw),
                    "rpc_slot": slot,
                }
            else:
                out[addr] = {
                    "found": True,
                    "program_owner": owner,
                    "program_label": "unsupported_program",
                    "program_supported": False,
                    "mint_0": None,
                    "mint_1": None,
                    "data_len": len(raw),
                    "rpc_slot": slot,
                }
        return slot, out

    def inspect_token_2022_mint(self, mint_address: str) -> dict[str, Any]:
        res = self._rpc("getAccountInfo", [mint_address, {"encoding": "jsonParsed"}])
        slot = int((res.get("context") or {}).get("slot") or 0)
        val = res.get("value") or {}
        if not val:
            return {"found": False, "rpc_slot": slot, "mint": mint_address}
        owner = val.get("owner", "")
        info = ((val.get("data") or {}).get("parsed") or {}).get("info") or {}
        scaled: dict[str, Any] | None = None
        pausable: dict[str, Any] | None = None
        ext_names: list[str] = []
        for ext in info.get("extensions", []):
            name = ext.get("extension", "")
            ext_names.append(name)
            if name == "scaledUiAmountConfig":
                scaled = ext.get("state")
            elif name == "pausableConfig":
                pausable = ext.get("state")
        return {
            "found": True,
            "mint": mint_address,
            "rpc_slot": slot,
            "is_token_2022": owner == TOKEN_2022_PROGRAM,
            "decimals": info.get("decimals"),
            "extensions": ext_names,
            "multiplier": float(scaled["multiplier"]) if scaled and scaled.get("multiplier") else None,
            "new_multiplier": float(scaled["newMultiplier"]) if scaled and scaled.get("newMultiplier") else None,
            "new_multiplier_effective_ts": int(scaled["newMultiplierEffectiveTimestamp"]) if scaled and scaled.get("newMultiplierEffectiveTimestamp") else None,
            "onchain_paused": bool(pausable.get("paused")) if pausable is not None else False,
            "pause_authority": (pausable or {}).get("authority"),
        }
