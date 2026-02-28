import asyncio
import logging
from urllib.parse import urlparse

from aiogram import Router
from aiogram.filters import Command, CommandStart
from aiogram.types import Message

from .config import settings
from .database import (
    add_monitor,
    get_monitor,
    get_monitors,
    remove_monitor,
    set_monitor_active,
)

logger = logging.getLogger(__name__)
router = Router()

# Set this event to trigger graceful shutdown from /stop command
stop_event: asyncio.Event | None = None


def _is_allowed(user_id: int) -> bool:
    allowed = settings.get_allowed_users()
    return not allowed or user_id in allowed


def _is_avito_url(url: str) -> bool:
    try:
        parsed = urlparse(url)
        return parsed.scheme in ("http", "https") and "avito.ru" in parsed.netloc
    except Exception:
        return False


def _monitors_text(monitors) -> str:
    if not monitors:
        return "У вас нет активных мониторов.\n\nДобавьте через /add &lt;URL&gt; [название]"
    lines = ["<b>Ваши мониторы:</b>\n"]
    for m in monitors:
        status = "▶️" if m.active else "⏸"
        label = m.label or "без названия"
        lines.append(f"{status} <b>#{m.id}</b> — {label}")
        lines.append(f"   <code>{m.url[:60]}{'…' if len(m.url) > 60 else ''}</code>\n")
    lines.append("Команды: /pause &lt;id&gt; · /resume &lt;id&gt; · /remove &lt;id&gt;")
    return "\n".join(lines)


@router.message(CommandStart())
async def cmd_start(message: Message) -> None:
    if not _is_allowed(message.from_user.id):
        return

    await message.answer(
        "👋 <b>Avito Monitor Bot</b>\n\n"
        "Я слежу за новыми объявлениями на Авито и сразу сообщаю о них.\n\n"
        "<b>Как добавить монитор:</b>\n"
        "1. Откройте avito.ru и настройте поиск с нужными фильтрами\n"
        "2. Скопируйте URL из адресной строки\n"
        "3. Отправьте мне: /add &lt;URL&gt; [название]\n\n"
        "<b>Доступные команды:</b>\n"
        "/add &lt;URL&gt; [название] — добавить монитор\n"
        "/list — список мониторов\n"
        "/pause &lt;id&gt; — приостановить\n"
        "/resume &lt;id&gt; — возобновить\n"
        "/remove &lt;id&gt; — удалить\n"
        "/stop — остановить бота",
        parse_mode="HTML",
    )


@router.message(Command("add"))
async def cmd_add(message: Message) -> None:
    if not _is_allowed(message.from_user.id):
        return

    args = (message.text or "").split(maxsplit=2)[1:]
    if not args:
        await message.answer(
            "Использование: /add &lt;URL&gt; [название]\n\n"
            "Пример:\n"
            "<code>/add https://www.avito.ru/moskva?q=монитор+27 Мониторы 27\"</code>",
            parse_mode="HTML",
        )
        return

    url = args[0]
    label = args[1] if len(args) > 1 else ""

    if not _is_avito_url(url):
        await message.answer("❌ Ссылка должна быть с сайта avito.ru")
        return

    monitors = await get_monitors(message.from_user.id)
    if len(monitors) >= 20:
        await message.answer("❌ Максимум 20 мониторов на пользователя")
        return

    monitor_id = await add_monitor(message.from_user.id, url, label)
    display = label or url[:50]
    await message.answer(
        f"✅ Монитор <b>#{monitor_id}</b> добавлен: {display}\n\n"
        f"Проверка каждые {settings.check_interval // 60} мин. "
        f"Первые объявления придут при следующей проверке.",
        parse_mode="HTML",
    )


@router.message(Command("list"))
async def cmd_list(message: Message) -> None:
    if not _is_allowed(message.from_user.id):
        return

    monitors = await get_monitors(message.from_user.id)
    await message.answer(_monitors_text(monitors), parse_mode="HTML")


@router.message(Command("remove"))
async def cmd_remove(message: Message) -> None:
    if not _is_allowed(message.from_user.id):
        return

    parts = (message.text or "").split()
    if len(parts) < 2 or not parts[1].isdigit():
        await message.answer("Использование: /remove &lt;id&gt;", parse_mode="HTML")
        return

    monitor_id = int(parts[1])
    ok = await remove_monitor(monitor_id, message.from_user.id)
    if ok:
        await message.answer(f"🗑 Монитор #{monitor_id} удалён")
    else:
        await message.answer(f"❌ Монитор #{monitor_id} не найден")


@router.message(Command("pause"))
async def cmd_pause(message: Message) -> None:
    if not _is_allowed(message.from_user.id):
        return

    parts = (message.text or "").split()
    if len(parts) < 2 or not parts[1].isdigit():
        await message.answer("Использование: /pause &lt;id&gt;", parse_mode="HTML")
        return

    monitor_id = int(parts[1])
    ok = await set_monitor_active(monitor_id, message.from_user.id, False)
    if ok:
        await message.answer(f"⏸ Монитор #{monitor_id} приостановлен")
    else:
        await message.answer(f"❌ Монитор #{monitor_id} не найден")


@router.message(Command("stop"))
async def cmd_stop(message: Message) -> None:
    allowed = settings.get_allowed_users()
    if allowed and message.from_user.id not in allowed:
        return
    # Only the first user in allowed list (or any user if list is empty) can stop
    await message.answer("🛑 Останавливаю бота...")
    if stop_event is not None:
        stop_event.set()


@router.message(Command("resume"))
async def cmd_resume(message: Message) -> None:
    if not _is_allowed(message.from_user.id):
        return

    parts = (message.text or "").split()
    if len(parts) < 2 or not parts[1].isdigit():
        await message.answer("Использование: /resume &lt;id&gt;", parse_mode="HTML")
        return

    monitor_id = int(parts[1])
    monitor = await get_monitor(monitor_id, message.from_user.id)
    if not monitor:
        await message.answer(f"❌ Монитор #{monitor_id} не найден")
        return

    ok = await set_monitor_active(monitor_id, message.from_user.id, True)
    if ok:
        await message.answer(f"▶️ Монитор #{monitor_id} возобновлён")
    else:
        await message.answer(f"❌ Монитор #{monitor_id} не найден")
