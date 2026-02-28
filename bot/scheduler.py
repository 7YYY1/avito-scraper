import asyncio
import logging

from aiogram import Bot

from .config import settings
from .database import get_all_active_monitors, get_seen_ids, mark_seen
from .parser import fetch_ads_with_retry

logger = logging.getLogger(__name__)


def _format_ad(ad, monitor_label: str) -> str:
    parts = [f"🔔 <b>{monitor_label}</b>\n"] if monitor_label else []
    parts.append(f"<b>{ad.title}</b>")
    parts.append(f"💰 {ad.price}")
    if ad.location:
        parts.append(f"📍 {ad.location}")
    if ad.description:
        parts.append(f"\n{ad.description}")
    parts.append(f'\n<a href="{ad.url}">Открыть объявление</a>')
    return "\n".join(parts)


async def check_monitor(bot: Bot, monitor) -> None:
    ads = await fetch_ads_with_retry(monitor.url)
    if not ads:
        logger.debug("No ads returned for monitor %s", monitor.id)
        return

    seen = await get_seen_ids(monitor.id)
    new_ads = [ad for ad in ads if ad.id not in seen]

    if not new_ads:
        return

    await mark_seen(monitor.id, [ad.id for ad in new_ads])

    for ad in new_ads:
        text = _format_ad(ad, monitor.label)
        try:
            if ad.image_url:
                await bot.send_photo(
                    chat_id=monitor.user_id,
                    photo=ad.image_url,
                    caption=text,
                    parse_mode="HTML",
                )
            else:
                await bot.send_message(
                    chat_id=monitor.user_id,
                    text=text,
                    parse_mode="HTML",
                    disable_web_page_preview=False,
                )
        except Exception as e:
            logger.error("Failed to send ad %s to user %s: %s", ad.id, monitor.user_id, e)
            try:
                await bot.send_message(
                    chat_id=monitor.user_id,
                    text=text,
                    parse_mode="HTML",
                    disable_web_page_preview=True,
                )
            except Exception:
                pass

        await asyncio.sleep(0.5)


async def run_checks(bot: Bot) -> None:
    monitors = await get_all_active_monitors()
    if not monitors:
        return

    logger.info("Checking %d active monitor(s)", len(monitors))
    for monitor in monitors:
        try:
            await check_monitor(bot, monitor)
        except Exception as e:
            logger.error("Error checking monitor %s: %s", monitor.id, e)
        await asyncio.sleep(2)


async def scheduler_loop(bot: Bot) -> None:
    logger.info("Scheduler started, interval=%ds", settings.check_interval)
    while True:
        try:
            await run_checks(bot)
        except Exception as e:
            logger.error("Scheduler cycle error: %s", e)
        await asyncio.sleep(settings.check_interval)
