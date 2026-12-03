"""
CHERNIHIV RP — SUPPORT BOT
Python 3.10+ | aiogram 3.26+ | SQLite

Run:
    python -m pip install -r requirements.txt
    python bot.py

Configure .env from .env.example before starting.
"""
import asyncio
import html
import logging
import os
import sqlite3
from pathlib import Path
from typing import Optional

from aiogram import Bot, Dispatcher, F, Router
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ChatType, ParseMode
from aiogram.filters import Command, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import (
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Message,
)
from dotenv import load_dotenv

load_dotenv()

BOT_TOKEN = os.getenv("BOT_TOKEN", "").strip()
GROUP_ID = int(os.getenv("GROUP_ID", "-1003287952590"))
COMPLAINT_THREAD_ID = int(os.getenv("COMPLAINT_THREAD_ID", "0"))
HELP_THREAD_ID = int(os.getenv("HELP_THREAD_ID", "0"))
DB_PATH = Path(os.getenv("DB_PATH", "data/support.sqlite3"))

# Custom emoji IDs provided by Chernihiv RP.
# Telegram's tg-emoji HTML entity requires a fallback character inside the tag.
EMOJI = {
    "telegram": ("5330237710655306682", "📱"),
    "complaint": ("5420323339723881652", "⚠️"),
    "help": ("5208614506099398888", "🔵"),
    "location": ("5391032818111363540", "📍"),
    "important": ("5467774851374683584", "🔥"),
    "description": ("5334882760735598374", "📝"),
    "reply": ("5303491544848834419", "💬"),
    "new": ("5945312890419419102", "📩"),
    "success": ("5208540237524911208", "✅"),
    "sent": ("5208788125857366775", "✅"),
    "back": ("5255703720078879038", "🔙"),
}


def em(key: str) -> str:
    emoji_id, fallback = EMOJI[key]
    return f'<tg-emoji emoji-id="{emoji_id}">{fallback}</tg-emoji>'


def em_id(key: str) -> str:
    return EMOJI[key][0]


def esc(value: object) -> str:
    return html.escape(str(value if value is not None else "—"))


def category_title(category: str, number: int) -> str:
    if category == "complaint":
        return f'{em("complaint")} <b>ЖАЛОБА №{number}</b>'
    return f'{em("help")} <b>ПОМОЩЬ №{number}</b>'


def configured_thread(category: str) -> int:
    return COMPLAINT_THREAD_ID if category == "complaint" else HELP_THREAD_ID


# ---------------- DATABASE ----------------


def db_connection() -> sqlite3.Connection:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH, timeout=30)
    conn.row_factory = sqlite3.Row
    return conn


def init_database() -> None:
    with db_connection() as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS counters (
                category TEXT PRIMARY KEY,
                last_number INTEGER NOT NULL DEFAULT 0
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS requests (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                category TEXT NOT NULL,
                number INTEGER NOT NULL,
                user_id INTEGER NOT NULL,
                full_name TEXT NOT NULL,
                telegram_username TEXT NOT NULL,
                game_username TEXT NOT NULL,
                location TEXT NOT NULL,
                description TEXT NOT NULL,
                thread_id INTEGER NOT NULL,
                group_message_id INTEGER,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                UNIQUE(category, number)
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS replies (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                request_id INTEGER NOT NULL,
                sender_id INTEGER NOT NULL,
                sender_role TEXT NOT NULL,
                message TEXT NOT NULL,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            )
        """)
        columns = {row["name"] for row in conn.execute("PRAGMA table_info(requests)")}
        if "group_message_id" not in columns:
            conn.execute("ALTER TABLE requests ADD COLUMN group_message_id INTEGER")


def create_request(data: dict, thread_id: int) -> tuple[int, int]:
    with db_connection() as conn:
        conn.execute(
            "INSERT OR IGNORE INTO counters(category, last_number) VALUES (?, 0)",
            (data["category"],),
        )
        conn.execute(
            "UPDATE counters SET last_number = last_number + 1 WHERE category = ?",
            (data["category"],),
        )
        number = conn.execute(
            "SELECT last_number FROM counters WHERE category = ?",
            (data["category"],),
        ).fetchone()["last_number"]
        cur = conn.execute("""
            INSERT INTO requests (
                category, number, user_id, full_name, telegram_username,
                game_username, location, description, thread_id
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            data["category"], number, data["user_id"], data["full_name"],
            data["telegram_username"], data["game_username"], data["location"],
            data["description"], thread_id,
        ))
        return int(cur.lastrowid), int(number)


def set_group_message_id(request_id: int, message_id: int) -> None:
    with db_connection() as conn:
        conn.execute(
            "UPDATE requests SET group_message_id = ? WHERE id = ?",
            (message_id, request_id),
        )


def get_request(request_id: int) -> Optional[dict]:
    with db_connection() as conn:
        row = conn.execute("SELECT * FROM requests WHERE id = ?", (request_id,)).fetchone()
        return dict(row) if row else None


def save_reply(request_id: int, sender_id: int, role: str, message: str) -> None:
    with db_connection() as conn:
        conn.execute(
            "INSERT INTO replies(request_id, sender_id, sender_role, message) VALUES (?, ?, ?, ?)",
            (request_id, sender_id, role, message),
        )


# ---------------- STATES ----------------


class RequestForm(StatesGroup):
    location = State()
    game_username = State()
    telegram_username = State()
    description = State()


class AdminReply(StatesGroup):
    waiting_for_text = State()


class PlayerReply(StatesGroup):
    waiting_for_text = State()


# ---------------- KEYBOARDS ----------------


def main_menu() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(
                text="ПОДАТЬ ЖАЛОБУ",
                callback_data="new:complaint",
                style="danger",
                icon_custom_emoji_id=em_id("complaint"),
            )
        ],
        [
            InlineKeyboardButton(
                text="СВЯЗАТЬСЯ С ХЕЛПЕРОМ",
                callback_data="new:help",
                style="primary",
                icon_custom_emoji_id=em_id("help"),
            )
        ],
    ])


def step_keyboard(can_go_back: bool = True) -> InlineKeyboardMarkup:
    rows = []
    if can_go_back:
        rows.append([
            InlineKeyboardButton(
                text="Назад",
                callback_data="form:back",
                style="primary",
                icon_custom_emoji_id=em_id("back"),
            )
        ])
    rows.append([
        InlineKeyboardButton(
            text="Отменить обращение",
            callback_data="form:cancel",
            style="primary",
            icon_custom_emoji_id=em_id("important"),
        )
    ])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def admin_reply_keyboard(request_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(
            text="ОТВЕТИТЬ ИГРОКУ",
            callback_data=f"admin_reply:{request_id}",
            style="primary",
            icon_custom_emoji_id=em_id("reply"),
        )
    ]])


def player_reply_keyboard(request_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(
            text="ОТВЕТИТЬ АДМИНИСТРАЦИИ",
            callback_data=f"player_reply:{request_id}",
            style="primary",
            icon_custom_emoji_id=em_id("reply"),
        )
    ]])


# ---------------- BOT ----------------

if not BOT_TOKEN:
    raise RuntimeError("Не задан BOT_TOKEN. Скопируйте .env.example в .env и добавьте токен.")

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
)
logger = logging.getLogger("chernihiv_support")

bot = Bot(
    token=BOT_TOKEN,
    default=DefaultBotProperties(parse_mode=ParseMode.HTML),
)
dp = Dispatcher(storage=MemoryStorage())
router = Router()
dp.include_router(router)


async def is_group_admin(user_id: int) -> bool:
    member = await bot.get_chat_member(GROUP_ID, user_id)
    return member.status in ("administrator", "creator")


async def ask_current_step(message: Message, state: FSMContext) -> None:
    current = await state.get_state()
    if current == RequestForm.location.state:
        await message.answer(
            f'{em("location")} <b>1. Место нахождения</b>\nГде вы находитесь на сервере?',
            reply_markup=step_keyboard(False),
        )
    elif current == RequestForm.game_username.state:
        await message.answer(
            f'{em("important")} <b>2. Игровой Username</b>\nУкажите ваш игровой никнейм.',
            reply_markup=step_keyboard(),
        )
    elif current == RequestForm.telegram_username.state:
        await message.answer(
            f'{em("telegram")} <b>3. Telegram Username</b>\nУкажите свой Telegram Username, например @username.\n'
            "Это нужно, чтобы администрация могла связаться с вами.",
            reply_markup=step_keyboard(),
        )
    elif current == RequestForm.description.state:
        await message.answer(
            f'{em("description")} <b>4. Описание ситуации</b>\nПодробно опишите жалобу или проблему.',
            reply_markup=step_keyboard(),
        )


@router.message(Command("id"))
async def command_id(message: Message) -> None:
    thread_id = message.message_thread_id or 1
    await message.reply(
        f'{em("telegram")} <b>ID этого чата:</b> <code>{message.chat.id}</code>\n'
        f'{em("important")} <b>ID этой ветки (thread_id):</b> <code>{thread_id}</code>'
    )


@router.message(CommandStart())
async def command_start(message: Message, state: FSMContext) -> None:
    await state.clear()
    await message.answer(
        f'{em("telegram")} <b>CHERNIHIV RP — SUPPORT</b>\n\n'
        "Добро пожаловать в службу поддержки Chernihiv RP!\n\n"
        "Выберите, с чем вам нужна помощь:",
        reply_markup=main_menu(),
    )


@router.message(Command("cancel"))
async def command_cancel(message: Message, state: FSMContext) -> None:
    await state.clear()
    await message.answer(f'{em("back")} Заполнение отменено.', reply_markup=main_menu())


@router.callback_query(F.data == "form:cancel")
async def cancel_form(call: CallbackQuery, state: FSMContext) -> None:
    await state.clear()
    if call.message:
        await call.message.answer(f'{em("back")} Обращение отменено.', reply_markup=main_menu())
    await call.answer("Отменено")


@router.callback_query(F.data == "form:back")
async def back_form(call: CallbackQuery, state: FSMContext) -> None:
    current = await state.get_state()
    previous = {
        RequestForm.game_username.state: RequestForm.location,
        RequestForm.telegram_username.state: RequestForm.game_username,
        RequestForm.description.state: RequestForm.telegram_username,
    }
    if current not in previous:
        await call.answer("Назад вернуться нельзя.", show_alert=True)
        return
    await state.set_state(previous[current])
    if call.message:
        await ask_current_step(call.message, state)
    await call.answer()


@router.callback_query(F.data.startswith("new:"))
async def start_request(call: CallbackQuery, state: FSMContext) -> None:
    category = call.data.split(":", 1)[1]
    if category not in ("complaint", "help"):
        await call.answer("Неизвестный раздел.", show_alert=True)
        return
    await state.clear()
    await state.update_data(
        category=category,
        user_id=call.from_user.id,
        full_name=call.from_user.full_name,
    )
    await state.set_state(RequestForm.location)
    if call.message:
        await ask_current_step(call.message, state)
    await call.answer()


@router.message(RequestForm.location)
async def form_location(message: Message, state: FSMContext) -> None:
    value = (message.text or "").strip()
    if len(value) < 2:
        await message.answer(f'{em("important")} Пожалуйста, укажите место текстом.')
        return
    await state.update_data(location=value)
    await state.set_state(RequestForm.game_username)
    await ask_current_step(message, state)


@router.message(RequestForm.game_username)
async def form_game_username(message: Message, state: FSMContext) -> None:
    value = (message.text or "").strip()
    if len(value) < 2:
        await message.answer(f'{em("important")} Пожалуйста, укажите игровой Username.')
        return
    await state.update_data(game_username=value)
    await state.set_state(RequestForm.telegram_username)
    await ask_current_step(message, state)


@router.message(RequestForm.telegram_username)
async def form_telegram_username(message: Message, state: FSMContext) -> None:
    value = (message.text or "").strip()
    if len(value) < 2:
        await message.answer(f'{em("important")} Укажите Telegram Username или напишите «нет».')
        return
    if value.lower() not in ("нет", "нету", "no"):
        value = "@" + value.lstrip("@")
    await state.update_data(telegram_username=value)
    await state.set_state(RequestForm.description)
    await ask_current_step(message, state)


@router.message(RequestForm.description)
async def form_description(message: Message, state: FSMContext) -> None:
    description = (message.text or "").strip()
    if len(description) < 5:
        await message.answer(f'{em("important")} Добавьте подробности (минимум 5 символов).')
        return

    data = await state.get_data()
    thread_id = configured_thread(data["category"])
    if thread_id <= 0:
        await message.answer(
            f'{em("complaint")} Администратор ещё не настроил ID темы форума.\n'
            "Отправьте команду /id в нужную ветку форума, чтобы узнать её ID, "
            "и впишите его в COMPLAINT_THREAD_ID / HELP_THREAD_ID в Render."
        )
        await state.clear()
        return

    data["description"] = description
    request_id, number = create_request(data, thread_id)
    title = category_title(data["category"], number)
    group_text = (
        f'{em("new")} <b>НОВОЕ ОБРАЩЕНИЕ CHERNIHIV RP</b>\n\n'
        f'{title}\n\n'
        f'{em("help")} <b>Игрок:</b> {esc(data["full_name"])}\n'
        f'{em("telegram")} <b>Telegram:</b> {esc(data["telegram_username"])}\n'
        f'{em("important")} <b>Telegram ID:</b> <code>{data["user_id"]}</code>\n'
        f'{em("success")} <b>Игровой Username:</b> {esc(data["game_username"])}\n'
        f'{em("location")} <b>Место нахождения:</b> {esc(data["location"])}\n\n'
        f'{em("description")} <b>Описание ситуации:</b>\n{esc(description)}'
    )
    try:
        sent = await bot.send_message(
            chat_id=GROUP_ID,
            message_thread_id=thread_id,
            text=group_text,
            reply_markup=admin_reply_keyboard(request_id),
        )
        set_group_message_id(request_id, sent.message_id)
    except Exception:
        logger.exception("Could not post request to admin group")
        await message.answer(
            f'{em("complaint")} Не удалось отправить обращение администрации.\n'
            "Проверьте ID темы форума, права бота и то, что группа является форумом."
        )
        await state.clear()
        return

    await message.answer(
        f'{em("sent")} <b>Ваше обращение отправлено!</b>\n\n{title}\n'
        "Администрация сможет ответить вам здесь, в личном чате с ботом.",
        reply_markup=main_menu(),
    )
    await state.clear()


@router.callback_query(F.data.startswith("admin_reply:"))
async def begin_admin_reply(call: CallbackQuery, state: FSMContext) -> None:
    try:
        request_id = int(call.data.split(":", 1)[1])
    except (ValueError, IndexError):
        await call.answer("Некорректный номер обращения.", show_alert=True)
        return
    request = get_request(request_id)
    if not request:
        await call.answer("Обращение не найдено.", show_alert=True)
        return
    try:
        if not await is_group_admin(call.from_user.id):
            await call.answer("Отвечать могут только администраторы группы.", show_alert=True)
            return
    except Exception:
        logger.exception("Admin permission check failed")
        await call.answer("Не удалось проверить права администратора.", show_alert=True)
        return

    await state.set_state(AdminReply.waiting_for_text)
    await state.update_data(request_id=request_id)
    if call.message:
        await call.message.answer(
            f'{em("reply")} <b>Ответ на {category_title(request["category"], request["number"])}</b>\n'
            "Напишите ответ следующим сообщением в этой теме.\n"
            "Для отмены отправьте /cancel."
        )
    await call.answer("Ожидаю текст ответа в этой теме.")


@router.message(AdminReply.waiting_for_text, F.chat.type.in_({ChatType.GROUP, ChatType.SUPERGROUP}))
async def send_admin_reply(message: Message, state: FSMContext) -> None:
    text = (message.text or "").strip()
    if not text:
        await message.answer(f'{em("important")} Отправьте ответ обычным текстовым сообщением.')
        return
    try:
        if not await is_group_admin(message.from_user.id):
            await state.clear()
            await message.answer(f'{em("complaint")} У вас нет прав администратора этой группы.')
            return
    except Exception:
        logger.exception("Admin permission re-check failed")
        await message.answer(f'{em("complaint")} Не удалось проверить права. Попробуйте позже.')
        return

    data = await state.get_data()
    request = get_request(int(data.get("request_id", 0)))
    if not request:
        await state.clear()
        await message.answer(f'{em("complaint")} Обращение не найдено.')
        return
    if message.chat.id != GROUP_ID or message.message_thread_id != request["thread_id"]:
        await message.answer(f'{em("important")} Ответьте в той же ветке, где было создано обращение.')
        return
    try:
        await bot.send_message(
            chat_id=request["user_id"],
            text=(
                f'{em("reply")} <b>Ответ администрации Chernihiv RP</b>\n\n'
                f'<b>{category_title(request["category"], request["number"])}</b>\n\n'
                f'{esc(text)}'
            ),
            reply_markup=player_reply_keyboard(request["id"]),
        )
        save_reply(request["id"], message.from_user.id, "admin", text)
    except Exception:
        logger.exception("Could not deliver admin reply")
        await message.answer(
            f'{em("complaint")} Не удалось доставить ответ. Игрок должен открыть бота и нажать /start, '
            "а также не блокировать его."
        )
        await state.clear()
        return
    await message.answer(f'{em("success")} Ответ отправлен игроку.')
    await state.clear()


@router.callback_query(F.data.startswith("player_reply:"))
async def begin_player_reply(call: CallbackQuery, state: FSMContext) -> None:
    try:
        request_id = int(call.data.split(":", 1)[1])
    except (ValueError, IndexError):
        await call.answer("Некорректный номер обращения.", show_alert=True)
        return
    request = get_request(request_id)
    if not request or request["user_id"] != call.from_user.id:
        await call.answer("Это обращение не принадлежит вашему аккаунту.", show_alert=True)
        return
    await state.set_state(PlayerReply.waiting_for_text)
    await state.update_data(request_id=request_id)
    if call.message:
        await call.message.answer(
            f'{em("reply")} <b>Ответ администрации на {category_title(request["category"], request["number"])}</b>\n'
            "Напишите сообщение одним текстовым сообщением.\nДля отмены отправьте /cancel."
        )
    await call.answer()


@router.message(PlayerReply.waiting_for_text, F.chat.type == ChatType.PRIVATE)
async def send_player_reply(message: Message, state: FSMContext) -> None:
    text = (message.text or "").strip()
    if not text:
        await message.answer(f'{em("important")} Отправьте текстовое сообщение.')
        return
    data = await state.get_data()
    request = get_request(int(data.get("request_id", 0)))
    if not request or request["user_id"] != message.from_user.id:
        await state.clear()
        await message.answer(f'{em("complaint")} Обращение не найдено.')
        return
    group_text = (
        f'{em("reply")} <b>ОТВЕТ ИГРОКА — {category_title(request["category"], request["number"])}</b>\n\n'
        f'{em("help")} <b>Игрок:</b> {esc(request["full_name"])}\n'
        f'{em("success")} <b>Игровой Username:</b> {esc(request["game_username"])}\n'
        f'{em("important")} <b>Telegram ID:</b> <code>{request["user_id"]}</code>\n\n'
        f'{em("description")} <b>Сообщение:</b>\n{esc(text)}'
    )
    try:
        await bot.send_message(
            chat_id=GROUP_ID,
            message_thread_id=request["thread_id"],
            text=group_text,
            reply_markup=admin_reply_keyboard(request["id"]),
        )
        save_reply(request["id"], message.from_user.id, "player", text)
    except Exception:
        logger.exception("Could not send player reply to admin topic")
        await message.answer(f'{em("complaint")} Не удалось отправить сообщение администрации.')
        await state.clear()
        return
    await message.answer(f'{em("sent")} Ваш ответ отправлен администрации.')
    await state.clear()


@router.message()
async def fallback(message: Message) -> None:
    if message.chat.type == ChatType.PRIVATE:
        await message.answer(
            f'{em("telegram")} Чтобы открыть меню поддержки, отправьте /start.',
            reply_markup=main_menu(),
        )


async def main() -> None:
    init_database()
    if COMPLAINT_THREAD_ID <= 0 or HELP_THREAD_ID <= 0:
        logger.warning("COMPLAINT_THREAD_ID / HELP_THREAD_ID are not configured.")
    logger.info("Chernihiv RP Support Bot is starting")
    try:
        await dp.start_polling(bot)
    finally:
        await bot.session.close()


if __name__ == "__main__":
    asyncio.run(main())

if __name__ == "__main__":
    asyncio.run(main())
