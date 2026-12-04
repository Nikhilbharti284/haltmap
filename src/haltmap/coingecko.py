from __future__ import annotations
import os
from typing import Any
import httpx

BASE_URL = "https://pro-api.coingecko.com/api/v3"

class CoinGeckoAnalystClient:
    def __init__(self, api_key: str | None = None) -> None:
        self.api_key = api_key or os.getenv("COINGECKO_API_KEY", "")
        if not self.api_key:
            raise ValueError("COINGECKO_API_KEY is required")

    def _get(self, path: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        headers = {"x-cg-pro-api-key": self.api_key, "accept": "application/json"}
        with httpx.Client(timeout=25.0) as client:
            resp = client.get(f"{BASE_URL}{path}", params=params, headers=headers)
            resp.raise_for_status()
            return resp.json()

    def megafilter_rwa_stock(self, page: int = 1) -> dict[str, Any]:
        return self._get(
            "/onchain/pools/megafilter",
            {
                "networks": "solana",
                "quote_token_preset": "rwa_stock",
                "include": "base_token,quote_token,dex",
                "page": page,
            },
        )

    def token_pools(self, mint: str, page: int = 1) -> dict[str, Any]:
        return self._get(f"/onchain/networks/solana/tokens/{mint}/pools", {"page": page})

    def pools_multi(self, addresses: list[str]) -> dict[str, Any]:
        return self._get(f"/onchain/networks/solana/pools/multi/{','.join(addresses[:30])}")

    def ohlcv_second(self, pool: str, limit: int = 30) -> dict[str, Any]:
        return self._get(
            f"/onchain/networks/solana/pools/{pool}/ohlcv/second",
            {"aggregate": 1, "limit": limit, "include_empty_intervals": "false"},
        )

    def trades_range(self, pool: str, start_ts: int, end_ts: int) -> dict[str, Any]:
        return self._get(
            f"/onchain/networks/solana/pools/{pool}/trades/range",
            {"from": start_ts, "to": end_ts, "include_anomalous": "true"},
        )
