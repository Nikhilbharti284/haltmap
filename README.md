# HaltMap — Corporate-Action Quoting Controls for Solana Desks

**HaltMap** answers an immediate operational question for Solana market makers, routing desks, and tokenized-equity (xStocks) teams:

> *"SPYx has a scheduled corporate action (multiplier activation). Which of our quoted markets must stop quoting — including indirect pools where SPYx is the quote currency like `$STONK/SPYx` — which can stay open, and what fresh evidence lets us resume?"*

- **Live Zero-Key Interactive Replay:** https://nikhilbharti284.github.io/haltmap/
- **Hackathon Track:** Trading & Financial Markets (CoinGecko API × Superteam *Long Tail* Solana Hackathon, Dec 2026)

## Why This Matters
When an xStocks Token-2022 asset undergoes a multiplier change, issuer guidance recommends pausing venue interactions around activation (e.g., ±15 minutes). Desks searching only for stock tickers on the base side miss indirect pools where the stock is the **quote currency** (`$STONK/SPYx`, `$SI/NVDAx`, `$Warren/BRK.Bx`). Furthermore, a pool displaying a chart price can still lack fresh, non-anomalous post-activation prints required to safely resume quoting.

HaltMap combines all three required layers into a deterministic, auditable decision record (`HOLD_QUOTES`, `KEEP_QUOTING`, `READY_TO_RESUME`, `REVIEW`) and keeps **desk quote-hold policy** cleanly separated from the **Token-2022 onchain pause flag** (`pausableConfig.paused`).

## How Coingecko API is used
All CoinGecko Analyst API calls run against `https://pro-api.coingecko.com/api/v3` via `src/haltmap/coingecko.py`:
1. **`GET /onchain/pools/megafilter?networks=solana&quote_token_preset=rwa_stock&include=base_token,quote_token,dex`** — Discovers Solana pools using tokenized stocks as the quote currency (capturing indirect exposure such as `$STONK/SPYx`).
2. **`GET /onchain/networks/solana/tokens/{mint}/pools`** — Discovers direct `SPYx` reference venues (`SPYx / USDC`).
3. **`GET /onchain/networks/solana/pools/multi/{addresses}`** — Retrieves live pool liquidity (`reserve_in_usd`), 24h volume, and base/quote mint orientation.
4. **`GET /onchain/networks/solana/pools/{pool}/ohlcv/second?aggregate=1&include_empty_intervals=false`** — Inspects 1-second candle granularity without fabricating empty intervals.
5. **`GET /onchain/networks/solana/pools/{pool}/trades/range?from=...&to=...&include_anomalous=true`** — Keeps flagged anomalous prints visible while excluding them from deterministic reopening evidence.

*Data Attribution: Powered by [CoinGecko API](https://www.coingecko.com/en/api).*

## How Solana is used
All onchain verification runs directly against Solana Mainnet RPC (`src/haltmap/solana_decode.py`) with zero private keys or mainnet spending:
1. **`getMultipleAccounts` (base64 binary decoding)** — Verifies each pool's program owner and decodes `mint_0` and `mint_1` directly from raw Solana account bytes for **Raydium CLMM** (`CAMMCzo5YL8w4VFF8KVHrK22GGUsp5VTaW7grrKgrWqK`, 1544 bytes, offsets `73:105` and `105:137`) and **Raydium CPMM** (`CPMMoo8L3F4NbTegBCKVNunggL7H1ZpdTHKxQB5qKP1C`, 637 bytes, offsets `168:200` and `200:232`). Unsupported programs (such as PumpSwap `pAMMBay6...`) are deterministically routed to `REVIEW`.
2. **`getAccountInfo` (`jsonParsed`) on Token-2022 mints** — Reads `scaledUiAmountConfig` (`multiplier`, `newMultiplier`, `newMultiplierEffectiveTimestamp`) and `pausableConfig` (`paused`, `authority`) directly from Solana mainnet for `SPYx` (`XsoCS1TfEyfFhfvj8EtZ528L3CaKBDBRqRapnBbDF2W`).

## Quickstart & Local Verification
```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
# Add your COINGECKO_API_KEY in .env (never commit .env)

# 1. Run deterministic unit + mainnet snapshot replay tests
PYTHONPATH=src pytest -v

# 2. Capture a fresh live mainnet snapshot into SQLite (data/haltmap.db) & docs/snapshot.json
PYTHONPATH=src python3 -m haltmap.collector

# 3. Preview the zero-key interactive desk console locally
python3 -m http.server 8000 --directory docs

## Screenshots
### 1. Inside Hold Window (`T − 5m`) — Indirect `$STONK/SPYx` Pool Flagged Onchain
![HaltMap Hold Window](docs/screenshots/01-hold-window.png)

### 2. Pre-Window (`T − 25m`) — Scheduled Hold Countdown
![HaltMap Pre-Window](docs/screenshots/02-pre-window.png)

### 3. Post-Activation Reopen Gate (`T + 20m`) — Fresh Non-Anomalous Prints Verified
![HaltMap Reopen Gate](docs/screenshots/03-reopen-gate.png)
