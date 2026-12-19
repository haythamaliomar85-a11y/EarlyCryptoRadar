import asyncio
import logging
import os
from datetime import datetime, timezone

import aiohttp
from telegram import Update
from telegram.ext import Application, CommandHandler, ContextTypes

BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
POLL_SECONDS = int(os.getenv("POLL_SECONDS", "90"))
MIN_LIQUIDITY_USD = float(os.getenv("MIN_LIQUIDITY_USD", "1000"))
WATCH_CHAINS = {x.strip().lower() for x in os.getenv("WATCH_CHAINS", "ethereum,solana").split(",") if x.strip()}

DEX_PROFILES_URL = "https://api.dexscreener.com/token-profiles/latest/v1"
DEX_TOKEN_URL = "https://api.dexscreener.com/latest/dex/tokens/{}"
GOPLUS_ETH_URL = "https://api.gopluslabs.io/api/v1/token_security/1"

logging.basicConfig(
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    level=os.getenv("LOG_LEVEL", "INFO").upper(),
)
log = logging.getLogger("early-crypto-radar")

# In-memory cache: resets when the worker restarts.
seen_tokens = set()
http_timeout = aiohttp.ClientTimeout(total=20)


def fmt_usd(value):
    try:
        return f"${float(value):,.0f}"
    except (TypeError, ValueError):
        return "N/A"


async def fetch_json(session, url, params=None):
    async with session.get(url, params=params) as response:
        response.raise_for_status()
        return await response.json()


async def get_token_pairs(session, chain, address):
    data = await fetch_json(session, DEX_TOKEN_URL.format(address))
    pairs = data.get("pairs") or []
    return [
        p for p in pairs
        if (p.get("chainId") or "").lower() == chain.lower()
    ]


async def ethereum_risk_summary(session, address):
    """Best-effort GoPlus check. Missing data is reported as unknown, not safe."""
    try:
        data = await fetch_json(
            session,
            GOPLUS_ETH_URL,
            params={"contract_addresses": address},
        )
        result = data.get("result") or {}
        item = result.get(address.lower()) or result.get(address) or {}
        if not item:
            return "Risk check: unavailable (unknown)"

        flags = []
        checks = {
            "is_honeypot": "honeypot",
            "cannot_sell_all": "cannot sell all",
            "owner_change_balance": "owner can change balances",
            "hidden_owner": "hidden owner",
            "selfdestruct": "self-destruct function",
            "is_blacklisted": "blacklist function",
        }
        for key, label in checks.items():
            if str(item.get(key, "0")) == "1":
                flags.append(label)

        if flags:
            return "Risk flags: " + ", ".join(flags)
        return "Risk check: no listed GoPlus flags detected (not a guarantee of safety)"
    except Exception as exc:
        log.warning("GoPlus check failed for %s: %s", address, exc)
        return "Risk check: unavailable (unknown)"


async def build_alert(session, token):
    chain = (token.get("chainId") or "").lower()
    address = token.get("tokenAddress") or ""
    if not chain or not address:
        return None

    pairs = await get_token_pairs(session, chain, address)
    if not pairs:
        return None

    # Prefer the pair with the greatest reported liquidity.
    pairs.sort(
        key=lambda p: float((p.get("liquidity") or {}).get("usd") or 0),
        reverse=True,
    )
    pair = pairs[0]
    liquidity = float((pair.get("liquidity") or {}).get("usd") or 0)
    if liquidity < MIN_LIQUIDITY_USD:
        return None

    base = pair.get("baseToken") or {}
    name = base.get("name") or token.get("description") or "Unknown token"
    symbol = base.get("symbol") or "?"
    url = pair.get("url") or token.get("url") or ""
    price = pair.get("priceUsd")
    fdv = pair.get("fdv")
    age = pair.get("pairCreatedAt")
    if age:
        created = datetime.fromtimestamp(age / 1000, tz=timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    else:
        created = "Unknown"

    if chain == "ethereum":
        risk = await ethereum_risk_summary(session, address)
    else:
        risk = "Risk check: automated contract check not configured for Solana yet (unknown)"

    return (
        "🔎 NEW TOKEN WATCH\n"
        f"Name: {name} ({symbol})\n"
        f"Network: {chain}\n"
        f"Address: `{address}`\n"
        f"Price: {fmt_usd(price) if price is not None else 'N/A'}\n"
        f"Liquidity: {fmt_usd(liquidity)}\n"
        f"FDV: {fmt_usd(fdv)}\n"
        f"Pair created: {created}\n"
        f"{risk}\n"
        f"Chart: {url or 'Not available'}\n\n"
        "⚠️ Early detection only. This is not a buy/sell recommendation. "
        "Unknown risk does not mean safe."
    )


async def scan_once(app):
    chat_id = os.getenv("TELEGRAM_CHAT_ID", "").strip()
    if not chat_id:
        log.info("TELEGRAM_CHAT_ID is not set; waiting for a user to send /start.")
        return

    async with aiohttp.ClientSession(timeout=http_timeout) as session:
        try:
            profiles = await fetch_json(session, DEX_PROFILES_URL)
        except Exception as exc:
            log.exception("Could not fetch latest token profiles: %s", exc)
            return

        if not isinstance(profiles, list):
            log.warning("Unexpected DexScreener response format")
            return

        for token in profiles:
            chain = (token.get("chainId") or "").lower()
            address = token.get("tokenAddress") or ""
            key = f"{chain}:{address.lower()}"
            if chain not in WATCH_CHAINS or not address or key in seen_tokens:
                continue

            # Mark only after successful processing, so temporary API failures can retry.
            try:
                alert = await build_alert(session, token)
                if alert:
                    await app.bot.send_message(
                        chat_id=chat_id,
                        text=alert,
                        parse_mode="Markdown",
                        disable_web_page_preview=True,
                    )
                seen_tokens.add(key)
            except Exception as exc:
                log.exception("Token processing failed (%s): %s", key, exc)


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    chat_id = update.effective_chat.id
    await update.message.reply_text(
        "✅ Early Crypto Radar is online.\n"
        f"Your chat ID: {chat_id}\n"
        "Add this number as TELEGRAM_CHAT_ID in Render, then redeploy.\n"
        "Commands: /start, /status, /help"
    )


async def status(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "🟢 Radar process is running.\n"
        f"Networks: {', '.join(sorted(WATCH_CHAINS))}\n"
        f"Scan interval: {POLL_SECONDS} seconds\n"
        f"Minimum liquidity: {fmt_usd(MIN_LIQUIDITY_USD)}\n"
        f"Seen this run: {len(seen_tokens)}"
    )


async def help_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "Early Crypto Radar commands:\n"
        "/start - connect and show your chat ID\n"
        "/status - show radar status\n"
        "/help - show commands\n\n"
        "Alerts are based on public DexScreener token-profile data. "
        "They may be delayed or incomplete."
    )


async def periodic_scan(context: ContextTypes.DEFAULT_TYPE):
    await scan_once(context.application)


def main():
    if not BOT_TOKEN:
        raise RuntimeError("Missing TELEGRAM_BOT_TOKEN environment variable")

    app = Application.builder().token(BOT_TOKEN).build()
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("status", status))
    app.add_handler(CommandHandler("help", help_command))
    app.job_queue.run_repeating(
        periodic_scan,
        interval=POLL_SECONDS,
        first=10,
        name="token-scanner",
    )
    log.info("Starting Early Crypto Radar")
    app.run_polling(drop_pending_updates=True)


if __name__ == "__main__":
    main()
