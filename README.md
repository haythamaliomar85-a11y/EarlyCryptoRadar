# EarlyCryptoRadar

A starter Telegram background worker that watches the latest token profiles exposed by DexScreener and sends alerts for Ethereum and Solana tokens when a trading pair and minimum liquidity are available.

## What it does
- Polls DexScreener's latest token profiles.
- Checks Ethereum and Solana profiles.
- Looks up token pairs and filters by minimum reported USD liquidity.
- Sends alerts to Telegram.
- Makes a best-effort GoPlus token-risk check for Ethereum. Solana contract-risk checks are currently marked unknown.

## Important limitations
- This is an initial monitoring scaffold, not a guaranteed earliest-launch detector.
- Public API coverage and rate limits can change; alerts may be delayed or incomplete.
- A missing risk result means **unknown**, not safe.
- The in-memory duplicate cache resets when the worker restarts.
- This software does not provide investment advice.

## Render setup
Create a **Background Worker** connected to this repository.

- Build command: `pip install -r requirements.txt`
- Start command: `python main.py`

Add environment variables in Render:
- `TELEGRAM_BOT_TOKEN` — a fresh token from BotFather. Do not put it in GitHub.
- `TELEGRAM_CHAT_ID` — obtain it by opening the bot and sending `/start`; the bot replies with your chat ID.
- `WATCH_CHAINS` — `ethereum,solana`
- `POLL_SECONDS` — `90`
- `MIN_LIQUIDITY_USD` — `1000`

After adding `TELEGRAM_CHAT_ID`, redeploy the worker.

## Local run
```bash
pip install -r requirements.txt
python main.py
```
