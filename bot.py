"""
Стартовый Telegram-бот для продажи услуг: меню, приём заявок, уведомление владельцу, SQLite.

Запуск:
    1) pip install -r requirements.txt
    2) получить токен у @BotFather
    3) set BOT_TOKEN=123456:AA...  (Windows)  /  export BOT_TOKEN=... (Linux)
    4) python bot.py

Свой ID (для ADMIN_IDS) узнать у @userinfobot.
"""

import asyncio
import logging
import os
from datetime import datetime
from html import escape

import aiosqlite
from aiogram import Bot, Dispatcher, F, Router
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.filters import Command, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import (CallbackQuery, InlineKeyboardButton,
                           InlineKeyboardMarkup, Message, ReplyKeyboardMarkup,
                           KeyboardButton)

# ------------------------------- настройки -------------------------------
def load_env(path: str = ".env") -> None:
    """Читает .env рядом с ботом, не переопределяя уже заданные переменные окружения."""
    if not os.path.exists(path):
        return
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, _, value = line.partition("=")
            os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


load_env()

BOT_TOKEN = os.getenv("BOT_TOKEN", "")          # токен от @BotFather
ADMIN_IDS = [int(x) for x in os.getenv("ADMIN_IDS", "").replace(" ", "").split(",") if x]
DB_PATH = os.getenv("DB_PATH", "leads.db")      # база заявок (файл рядом с ботом)

SERVICES = [
    ("Стрижка", "Мужская стрижка — 1500 ₽, 40 минут"),
    ("Окрашивание", "Окрашивание + уход — от 4000 ₽, 2 часа"),
    ("Консультация", "Разбор задачи онлайн — 1000 ₽, 30 минут"),
]

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")

router = Router()


# ------------------------------- база данных -------------------------------
async def db_init() -> None:
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            """CREATE TABLE IF NOT EXISTS leads (
                   id        INTEGER PRIMARY KEY AUTOINCREMENT,
                   user_id   INTEGER NOT NULL,
                   username  TEXT,
                   name      TEXT    NOT NULL,
                   phone     TEXT    NOT NULL,
                   service   TEXT    NOT NULL,
                   comment   TEXT,
                   created_at TEXT   NOT NULL,
                   status    TEXT    NOT NULL DEFAULT 'new'
               )"""
        )
        await db.commit()


async def db_add_lead(user_id: int, username: str | None, name: str, phone: str,
                      service: str, comment: str) -> int:
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(
            """INSERT INTO leads (user_id, username, name, phone, service, comment, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?)""",
            (user_id, username, name, phone, service, comment,
             datetime.now().strftime("%d.%m.%Y %H:%M")),
        )
        await db.commit()
        return cur.lastrowid


async def db_user_leads(user_id: int) -> list[tuple]:
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(
            "SELECT service, created_at, status FROM leads WHERE user_id = ? ORDER BY id DESC LIMIT 10",
            (user_id,),
        )
        return await cur.fetchall()


async def db_stats() -> tuple[int, int]:
    async with aiosqlite.connect(DB_PATH) as db:
        total = (await (await db.execute("SELECT COUNT(*) FROM leads")).fetchone())[0]
        new = (await (await db.execute("SELECT COUNT(*) FROM leads WHERE status = 'new'")).fetchone())[0]
        return total, new


# ------------------------------- клавиатуры -------------------------------
def main_menu() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text="🛠 Услуги"), KeyboardButton(text="✍️ Оставить заявку")],
            [KeyboardButton(text="📋 Мои заявки"), KeyboardButton(text="📞 Связаться")],
        ],
        resize_keyboard=True,
    )


def services_kb() -> InlineKeyboardMarkup:
    rows = [[InlineKeyboardButton(text=t, callback_data=f"svc:{t}")] for t, _ in SERVICES]
    rows.append([InlineKeyboardButton(text="✍️ Оставить заявку", callback_data="lead_start")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def services_text() -> str:
    return "\n\n".join(f"<b>{escape(t)}</b>\n{escape(d)}" for t, d in SERVICES)


# ------------------------------- состояния -------------------------------
class LeadForm(StatesGroup):
    name = State()
    phone = State()
    service = State()
    comment = State()


# ------------------------------- хендлеры -------------------------------
@router.message(CommandStart())
async def cmd_start(message: Message, state: FSMContext) -> None:
    await state.clear()
    await message.answer(
        f"Здравствуйте, {escape(message.from_user.full_name)}!\n\n"
        "Это бот записи. Здесь можно посмотреть услуги и оставить заявку — "
        "я передам её специалисту, и он свяжется с вами.",
        reply_markup=main_menu(),
    )


@router.message(Command("help"))
async def cmd_help(message: Message) -> None:
    await message.answer(
        "/start — меню\n/services — услуги\n/lead — оставить заявку\n/my — мои заявки\n"
        "/stats — статистика (только для владельца)",
        reply_markup=main_menu(),
    )


@router.message(F.text == "🛠 Услуги")
@router.message(Command("services"))
async def show_services(message: Message) -> None:
    await message.answer("<b>Услуги и цены</b>\n\n" + services_text(),
                         reply_markup=services_kb())


@router.callback_query(F.data == "lead_start")
async def cb_lead_start(callback: CallbackQuery, state: FSMContext) -> None:
    await callback.answer()
    await start_lead(callback.message, state)


@router.message(F.text == "✍️ Оставить заявку")
@router.message(Command("lead"))
async def start_lead(message: Message, state: FSMContext) -> None:
    await state.set_state(LeadForm.name)
    await message.answer("Как вас зовут?", reply_markup=main_menu())


@router.message(LeadForm.name)
async def lead_name(message: Message, state: FSMContext) -> None:
    if len(message.text.strip()) < 2:
        await message.answer("Слишком коротко. Напишите имя ещё раз.")
        return
    await state.update_data(name=message.text.strip())
    await state.set_state(LeadForm.phone)
    await message.answer("Телефон или @username для связи?\nНапример: +7 999 123-45-67")


@router.message(LeadForm.phone)
async def lead_phone(message: Message, state: FSMContext) -> None:
    if len(message.text.strip()) < 5:
        await message.answer("Проверьте номер, он слишком короткий.")
        return
    await state.update_data(phone=message.text.strip())
    await state.set_state(LeadForm.service)
    await message.answer("Какую услугу вы хотите?", reply_markup=services_kb())


@router.callback_query(F.data.startswith("svc:"))
async def cb_pick_service(callback: CallbackQuery, state: FSMContext) -> None:
    """Выбор услуги: из каталога (старт заявки) или из формы (шаг «комментарий»)."""
    service = callback.data.split(":", 1)[1]
    await state.update_data(service=service)
    await callback.answer(f"Выбрано: {service}")
    state_now = await state.get_state()
    if state_now == LeadForm.service.state:
        await state.set_state(LeadForm.comment)
        await callback.message.answer("Комментарий: удобное время, пожелания?\n"
                                      "Если нечего добавить — напишите «нет».")
    elif state_now == LeadForm.comment.state:
        await callback.message.answer(f"Услуга изменена на <b>{escape(service)}</b>. "
                                      "Напишите комментарий или «нет».")
    else:
        await state.set_state(LeadForm.name)
        await callback.message.answer(f"Вы выбрали: <b>{escape(service)}</b>\n\nКак вас зовут?")


@router.message(LeadForm.service)
async def lead_service_text(message: Message, state: FSMContext) -> None:
    await message.answer("Выберите услугу кнопкой ниже 👇", reply_markup=services_kb())


@router.message(LeadForm.comment)
async def lead_comment(message: Message, state: FSMContext) -> None:
    data = await state.get_data()
    comment = message.text.strip()
    lead_id = await db_add_lead(
        user_id=message.from_user.id,
        username=message.from_user.username,
        name=data["name"],
        phone=data["phone"],
        service=data["service"],
        comment=comment,
    )
    await state.clear()

    await message.answer(
        f"✅ Заявка №{lead_id} принята!\n\n"
        f"<b>Имя:</b> {escape(data['name'])}\n"
        f"<b>Телефон:</b> {escape(data['phone'])}\n"
        f"<b>Услуга:</b> {escape(data['service'])}\n"
        f"<b>Комментарий:</b> {escape(comment)}\n\n"
        "Мы свяжемся с вами в ближайшее время.",
        reply_markup=main_menu(),
    )

    text = (
        f"🔔 <b>Новая заявка №{lead_id}</b>\n\n"
        f"<b>Имя:</b> {escape(data['name'])}\n"
        f"<b>Телефон:</b> {escape(data['phone'])}\n"
        f"<b>Услуга:</b> {escape(data['service'])}\n"
        f"<b>Комментарий:</b> {escape(comment)}\n"
        f"<b>Клиент:</b> {escape(message.from_user.full_name)}"
        + (f" (@{message.from_user.username})" if message.from_user.username else "")
    )
    kb = InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(text="✅ В работе", callback_data=f"st:work:{lead_id}"),
        InlineKeyboardButton(text="🏁 Закрыть", callback_data=f"st:done:{lead_id}"),
    ]])
    for admin_id in ADMIN_IDS:
        try:
            await message.bot.send_message(admin_id, text, reply_markup=kb)
        except Exception as exc:                      # админ не начал чат с ботом и т.п.
            logging.warning("Не удалось отправить заявку админу %s: %s", admin_id, exc)


@router.callback_query(F.data.startswith("st:"))
async def cb_set_status(callback: CallbackQuery) -> None:
    if callback.from_user.id not in ADMIN_IDS:
        await callback.answer("Недостаточно прав", show_alert=True)
        return
    _, status, lead_id = callback.data.split(":")
    labels = {"work": "в работе", "done": "закрыта"}
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("UPDATE leads SET status = ? WHERE id = ?", (status, lead_id))
        await db.commit()
    await callback.answer(f"Заявка №{lead_id} — {labels.get(status, status)}")
    await callback.message.edit_reply_markup(reply_markup=None)
    await callback.message.answer(f"Статус заявки №{lead_id}: <b>{labels.get(status, status)}</b>")


@router.message(F.text == "📋 Мои заявки")
@router.message(Command("my"))
async def my_leads(message: Message) -> None:
    rows = await db_user_leads(message.from_user.id)
    if not rows:
        await message.answer("У вас пока нет заявок. Нажмите «✍️ Оставить заявку».")
        return
    statuses = {"new": "🕓 новая", "work": "⚙️ в работе", "done": "✅ закрыта"}
    body = "\n".join(f"• {escape(s)} — {d} ({statuses.get(st, st)})" for s, d, st in rows)
    await message.answer(f"<b>Ваши заявки</b>\n\n{body}")


@router.message(F.text == "📞 Связаться")
async def contacts(message: Message) -> None:
    await message.answer(
        "Напишите нам: @ваш_ник\nТелефон: +7 000 000-00-00\n"
        "Работаем ежедневно 10:00–20:00."
    )


@router.message(Command("stats"))
async def cmd_stats(message: Message) -> None:
    if message.from_user.id not in ADMIN_IDS:
        await message.answer("Команда доступна только владельцу.")
        return
    total, new = await db_stats()
    await message.answer(f"<b>Статистика</b>\n\nВсего заявок: {total}\nНовых: {new}")


@router.message(F.text)
async def fallback(message: Message) -> None:
    await message.answer("Не понял сообщение. Воспользуйтесь кнопками меню 👇",
                         reply_markup=main_menu())


# ------------------------------- запуск -------------------------------
async def main() -> None:
    if not BOT_TOKEN:
        raise SystemExit("Не задан BOT_TOKEN. Получите токен у @BotFather и задайте переменную окружения.")
    if not ADMIN_IDS:
        logging.warning("ADMIN_IDS пуст — уведомления о заявках никому не придут.")

    await db_init()
    bot = Bot(BOT_TOKEN, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
    dp = Dispatcher(storage=MemoryStorage())
    dp.include_router(router)

    me = await bot.get_me()
    logging.info("Бот запущен: @%s", me.username)
    await bot.delete_webhook(drop_pending_updates=True)
    await dp.start_polling(bot)


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except (KeyboardInterrupt, SystemExit) as exc:
        print(f"Остановлено: {exc}")
