import asyncio
import logging

from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode

from .config import settings
from .database import init_db
from . import handlers
from .handlers import router
from .parser import close_session
from .scheduler import scheduler_loop

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger(__name__)


async def main() -> None:
    await init_db()

    stop_event = asyncio.Event()
    handlers.stop_event = stop_event

    bot = Bot(
        token=settings.bot_token,
        default=DefaultBotProperties(parse_mode=ParseMode.HTML),
    )
    dp = Dispatcher()
    dp.include_router(router)

    scheduler_task = asyncio.create_task(scheduler_loop(bot))
    stop_task = asyncio.create_task(stop_event.wait())

    logger.info("Bot started")
    try:
        polling_task = asyncio.create_task(
            dp.start_polling(bot, allowed_updates=["message"])
        )
        # Stop as soon as either polling ends or /stop is triggered
        done, pending = await asyncio.wait(
            [polling_task, stop_task],
            return_when=asyncio.FIRST_COMPLETED,
        )
        for task in pending:
            task.cancel()
            try:
                await task
            except (asyncio.CancelledError, Exception):
                pass
    finally:
        scheduler_task.cancel()
        try:
            await scheduler_task
        except asyncio.CancelledError:
            pass
        await close_session()
        await bot.session.close()
        logger.info("Bot stopped")


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass
