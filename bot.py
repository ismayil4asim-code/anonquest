import asyncio
import logging
from aiogram import Bot, Dispatcher, F
from aiogram.client.default import DefaultBotProperties
from aiogram.types import (
    Message, CallbackQuery,
    InlineKeyboardMarkup, InlineKeyboardButton,
    LabeledPrice, PreCheckoutQuery,
)
from aiogram.enums import ChatMemberStatus
from aiogram.filters import CommandStart, Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.storage.memory import MemoryStorage

import config
import database as db

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

bot = Bot(token=config.BOT_TOKEN, default=DefaultBotProperties(parse_mode="HTML"))
dp = Dispatcher(storage=MemoryStorage())

# Стоимость пакета раскрытий
REVEAL_PRICE_STARS = 50
REVEAL_CREDITS_AMOUNT = 50


# FSM
class AskState(StatesGroup):
    waiting_question = State()

class AnswerState(StatesGroup):
    waiting_answer = State()

class SetChannelState(StatesGroup):
    waiting_channel = State()


# ─── Helpers ───────────────────────────────────────────────────────────────

def my_link_keyboard(user_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(text="🔗 Моя ссылка для вопросов", callback_data="my_link")
    ]])


def subscribe_keyboard() -> InlineKeyboardMarkup:
    channel = config.CHANNEL_ID
    if isinstance(channel, int):
        url = f"https://t.me/c/{str(channel).lstrip('-100')}"
    else:
        url = f"https://t.me/{str(channel).lstrip('@')}"
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="📢 Подписаться", url=url)],
        [InlineKeyboardButton(text="✅ Я подписался", callback_data="check_sub")]
    ])


async def is_subscribed(user_id: int) -> bool:
    try:
        member = await bot.get_chat_member(config.CHANNEL_ID, user_id)
        logger.info(f"[SUB CHECK] user_id={user_id} status={member.status!r}")
        return member.status in (
            ChatMemberStatus.MEMBER,
            ChatMemberStatus.ADMINISTRATOR,
            ChatMemberStatus.CREATOR,
        )
    except Exception as e:
        logger.error(f"[SUB CHECK ERROR] user_id={user_id} error={e}")
        return False


async def require_subscription(message: Message) -> bool:
    if await is_subscribed(message.from_user.id):
        return True
    await message.answer(
        "📢 Для использования бота необходимо подписаться на наш канал.",
        reply_markup=subscribe_keyboard()
    )
    return False


async def bot_is_admin_in_channel(channel_id) -> bool:
    try:
        me = await bot.get_me()
        member = await bot.get_chat_member(channel_id, me.id)
        return member.status in (ChatMemberStatus.ADMINISTRATOR, ChatMemberStatus.CREATOR)
    except Exception as e:
        logger.error(f"[CHANNEL ADMIN CHECK] error={e}")
        return False


def _build_qa_text(question_text: str, answer_text: str) -> str:
    """Формирует единый текст карточки вопрос+ответ."""
    return (
        f"❓ <b>Вопрос:</b>\n"
        f"<i>{question_text}</i>\n\n"
        f"✉️ <b>Ответ автора:</b>\n"
        f"<i>{answer_text}</i>"
    )


async def _send_qa_card(chat_id, question, answer_text: str, ask_button_author_id=None):
    """Публикует карточку вопрос+ответ одним сообщением."""
    ask_url = f"https://t.me/{config.BOT_USERNAME}?start={ask_button_author_id}"
    kb = InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(text="❓ Задать вопрос автору", url=ask_url)
    ]]) if ask_button_author_id else None

    text = _build_qa_text(question["text"], answer_text)
    await bot.send_message(chat_id, text, reply_markup=kb)


# ─── /start ────────────────────────────────────────────────────────────────

@dp.message(CommandStart())
async def cmd_start(message: Message, state: FSMContext):
    user = message.from_user
    db.upsert_user(user.id, user.username, user.first_name)

    if not await is_subscribed(user.id):
        args = message.text.split(maxsplit=1)
        payload = args[1] if len(args) > 1 else ""
        await state.update_data(start_payload=payload)
        await message.answer("📢 Для использования бота необходимо подписаться на наш канал.", reply_markup=subscribe_keyboard())
        return

    args = message.text.split(maxsplit=1)
    if len(args) > 1 and args[1] != "menu":
        await handle_deep_link(message, state, args[1])
    else:
        await show_main_menu(message)


async def show_main_menu(message: Message):
    user_id = message.from_user.id
    link = f"https://t.me/{config.BOT_USERNAME}?start={user_id}"
    author_channel = db.get_author_channel(user_id)
    credits = db.get_reveal_credits(user_id)
    channel_info = f"\n📢 Твой канал для публикаций: <b>{author_channel}</b>" if author_channel else "\n📢 <i>Канал не подключён</i> — /setchannel"
    await message.answer(
        f"👋 Привет, <b>{message.from_user.first_name}</b>!\n\n"
        f"Вот твоя персональная ссылка для анонимных вопросов:\n"
        f"<code>{link}</code>\n"
        f"{channel_info}\n\n"
        f"🔍 Кредитов раскрытия: <b>{credits}</b> — /buyreveal\n\n"
        f"📋 /questions — новые вопросы\n"
        f"📢 /setchannel — подключить свой канал\n"
        f"🔗 /mylink — моя ссылка"
    )


async def handle_deep_link(message: Message, state: FSMContext, payload: str):
    try:
        author_id = int(payload)
    except ValueError:
        await show_main_menu(message)
        return

    if author_id == message.from_user.id:
        await message.answer("😅 Нельзя задать вопрос самому себе!\n\nЭто твоя ссылка — поделись ею с другими.", reply_markup=my_link_keyboard(message.from_user.id))
        return

    author = db.get_user(author_id)
    if not author:
        await message.answer("❌ Пользователь не найден.")
        return

    name = author["first_name"] or "пользователю"
    await state.set_state(AskState.waiting_question)
    await state.update_data(author_id=author_id)
    await message.answer(
        f"✉️ Задайте анонимный вопрос для <b>{name}</b>.\n\n"
        f"Напишите его в следующем сообщении — отправитель останется полностью анонимным."
    )


# ─── Проверка подписки ─────────────────────────────────────────────────────

@dp.callback_query(F.data == "check_sub")
async def check_sub_callback(call: CallbackQuery, state: FSMContext):
    if not await is_subscribed(call.from_user.id):
        await call.answer("❌ Вы ещё не подписались!", show_alert=True)
        return

    await call.message.delete()
    db.upsert_user(call.from_user.id, call.from_user.username, call.from_user.first_name)
    data = await state.get_data()
    payload = data.get("start_payload", "")

    if payload and payload != "menu":
        try:
            author_id = int(payload)
        except ValueError:
            await show_main_menu_by_id(call.message, call.from_user)
            return

        if author_id == call.from_user.id:
            await show_main_menu_by_id(call.message, call.from_user)
            return

        author = db.get_user(author_id)
        if not author:
            await call.message.answer("❌ Пользователь не найден.")
            return

        name = author["first_name"] or "пользователю"
        await state.set_state(AskState.waiting_question)
        await state.update_data(author_id=author_id)
        await call.message.answer(
            f"✅ Отлично! Задайте анонимный вопрос для <b>{name}</b>.\n\nНапишите его в следующем сообщении:"
        )
    else:
        await show_main_menu_by_id(call.message, call.from_user)


async def show_main_menu_by_id(message: Message, user):
    link = f"https://t.me/{config.BOT_USERNAME}?start={user.id}"
    author_channel = db.get_author_channel(user.id)
    credits = db.get_reveal_credits(user.id)
    channel_info = f"\n📢 Твой канал для публикаций: <b>{author_channel}</b>" if author_channel else "\n📢 <i>Канал не подключён</i> — /setchannel"
    await message.answer(
        f"✅ Подписка подтверждена!\n\n"
        f"👋 Привет, <b>{user.first_name}</b>!\n\n"
        f"Вот твоя персональная ссылка для анонимных вопросов:\n"
        f"<code>{link}</code>\n"
        f"{channel_info}\n\n"
        f"🔍 Кредитов раскрытия: <b>{credits}</b> — /buyreveal\n\n"
        f"📋 /questions — новые вопросы\n"
        f"📢 /setchannel — подключить свой канал\n"
        f"🔗 /mylink — моя ссылка"
    )


# ─── Кнопка «Моя ссылка» ──────────────────────────────────────────────────

@dp.callback_query(F.data == "my_link")
async def my_link_callback(call: CallbackQuery):
    link = f"https://t.me/{config.BOT_USERNAME}?start={call.from_user.id}"
    await call.answer()
    await call.message.answer(f"🔗 Твоя ссылка:\n<code>{link}</code>")


# ─── /setchannel ──────────────────────────────────────────────────────────

@dp.message(Command("setchannel"))
async def cmd_setchannel(message: Message, state: FSMContext):
    if not await require_subscription(message):
        return
    await state.set_state(SetChannelState.waiting_channel)
    await message.answer(
        "📢 <b>Подключение канала для публикаций</b>\n\n"
        "Отправь username своего канала в формате <code>@mychannel</code>\n\n"
        "⚠️ <b>Важно:</b> сначала добавь бота в администраторы канала "
        "с правом публикации сообщений.\n\n"
        "Для отмены — /cancel"
    )


@dp.message(SetChannelState.waiting_channel)
async def receive_channel(message: Message, state: FSMContext):
    if message.text and message.text.strip() == "/cancel":
        await state.clear()
        await message.answer("❌ Отменено.")
        return

    if not message.text:
        await message.answer("⚠️ Отправь username канала текстом, например: <code>@mychannel</code>")
        return

    channel_input = message.text.strip()
    if not channel_input.startswith("@"):
        channel_input = "@" + channel_input

    await message.answer("⏳ Проверяю доступ к каналу...")

    if not await bot_is_admin_in_channel(channel_input):
        await message.answer(
            f"❌ Не удалось подтвердить права бота в канале <b>{channel_input}</b>.\n\n"
            f"Убедись что:\n"
            f"1. Канал существует\n"
            f"2. Бот добавлен как администратор\n"
            f"3. У бота есть право публикации сообщений\n\n"
            f"Попробуй снова или /cancel"
        )
        return

    db.set_author_channel(message.from_user.id, channel_input)
    await state.clear()
    await message.answer(
        f"✅ <b>Канал {channel_input} успешно подключён!</b>\n\n"
        f"После ответа на вопрос бот предложит опубликовать его в канал.\n\n"
        f"Чтобы отвязать канал — /removechannel"
    )


@dp.message(Command("removechannel"))
async def cmd_removechannel(message: Message):
    if not await require_subscription(message):
        return
    channel = db.get_author_channel(message.from_user.id)
    if not channel:
        await message.answer("У тебя нет подключённого канала.")
        return
    db.remove_author_channel(message.from_user.id)
    await message.answer(f"✅ Канал <b>{channel}</b> отвязан.")


# ─── Приём вопроса ─────────────────────────────────────────────────────────

@dp.message(AskState.waiting_question)
async def receive_question(message: Message, state: FSMContext):
    if not await is_subscribed(message.from_user.id):
        await state.clear()
        await message.answer("📢 Необходимо подписаться на канал.", reply_markup=subscribe_keyboard())
        return

    if not message.text:
        await message.answer("⚠️ Пожалуйста, отправьте текстовый вопрос.")
        return

    data = await state.get_data()
    author_id = data["author_id"]
    asker_id = message.from_user.id

    q_id = db.add_question(author_id, asker_id, message.text, message.message_id, message.chat.id)
    await state.clear()

    # Кнопки для автора: Ответить + Узнать кто спросил
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="💬 Ответить", callback_data=f"answer:{q_id}")],
        [InlineKeyboardButton(text="🔍 Узнать кто спросил", callback_data=f"reveal:{q_id}")]
    ])
    await bot.send_message(
        author_id,
        f"❓ <b>Новый анонимный вопрос:</b>\n\n<i>{message.text}</i>",
        reply_markup=kb
    )

    asker_link = f"https://t.me/{config.BOT_USERNAME}?start={asker_id}"
    await message.answer(
        "✅ <b>Вопрос отправлен анонимно!</b>\n\n"
        "Когда автор ответит — ты получишь ответ прямо здесь.\n\n"
        "🔗 Хочешь тоже получать анонимные вопросы? Вот твоя ссылка:\n"
        f"<code>{asker_link}</code>"
    )


# ─── Ответ на вопрос ───────────────────────────────────────────────────────

@dp.callback_query(F.data.startswith("answer:"))
async def answer_start(call: CallbackQuery, state: FSMContext):
    q_id = int(call.data.split(":")[1])
    question = db.get_question(q_id)

    if not question:
        await call.answer("❌ Вопрос не найден.", show_alert=True)
        return
    if question["author_id"] != call.from_user.id:
        await call.answer("⛔ Это не ваш вопрос.", show_alert=True)
        return
    if question["status"] == "answered":
        await call.answer("✅ Вы уже ответили на этот вопрос.", show_alert=True)
        return

    await state.set_state(AnswerState.waiting_answer)
    await state.update_data(question_id=q_id)
    await call.message.answer(
        f"✍️ <b>Напишите ответ на вопрос:</b>\n\n<i>{question['text']}</i>"
    )
    await call.answer()


@dp.message(AnswerState.waiting_answer)
async def receive_answer(message: Message, state: FSMContext):
    if not message.text:
        await message.answer("⚠️ Пожалуйста, отправьте текстовый ответ.")
        return

    data = await state.get_data()
    q_id = data["question_id"]
    question = db.get_question(q_id)

    db.save_answer(q_id, message.text, message.message_id, message.chat.id)
    await state.clear()

    author_id = message.from_user.id
    answer_text = message.text

    # Отправляем задавшему одним сообщением
    await _send_qa_card(
        chat_id=question["asker_id"],
        question=question,
        answer_text=answer_text,
        ask_button_author_id=author_id
    )

    # Превью для автора одним сообщением
    await message.answer("✅ <b>Ответ отправлен!</b> Вот как это выглядит у получателя:")
    await _send_qa_card(
        chat_id=message.chat.id,
        question=question,
        answer_text=answer_text,
        ask_button_author_id=author_id
    )

    # Предложение опубликовать в канал
    author_channel = db.get_author_channel(author_id)
    if author_channel:
        kb = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text=f"📢 Опубликовать в {author_channel}", callback_data=f"publish:{q_id}")],
            [InlineKeyboardButton(text="❌ Не публиковать", callback_data=f"nopublish:{q_id}")]
        ])
        await message.answer(
            f"📢 Хочешь опубликовать этот вопрос и ответ в канал <b>{author_channel}</b>?",
            reply_markup=kb
        )


# ─── Публикация в канал ────────────────────────────────────────────────────

@dp.callback_query(F.data.startswith("publish:"))
async def publish_to_channel(call: CallbackQuery):
    q_id = int(call.data.split(":")[1])
    question = db.get_question(q_id)

    if not question:
        await call.answer("❌ Вопрос не найден.", show_alert=True)
        return
    if question["author_id"] != call.from_user.id:
        await call.answer("⛔ Нет доступа.", show_alert=True)
        return

    author_channel = db.get_author_channel(call.from_user.id)
    if not author_channel:
        await call.answer("❌ Канал не подключён.", show_alert=True)
        return

    if not await bot_is_admin_in_channel(author_channel):
        await call.answer("❌ Бот больше не является администратором канала.", show_alert=True)
        return

    if not question["answer"]:
        await call.answer("❌ Нет ответа для публикации.", show_alert=True)
        return

    try:
        await _send_qa_card(
            chat_id=author_channel,
            question=question,
            answer_text=question["answer"],
            ask_button_author_id=call.from_user.id
        )
        await call.message.edit_reply_markup(reply_markup=None)
        await call.message.answer(f"✅ Опубликовано в <b>{author_channel}</b>!")
    except Exception as e:
        logger.error(f"[PUBLISH ERROR] {e}")
        await call.answer(f"❌ Ошибка публикации: {e}", show_alert=True)

    await call.answer()


@dp.callback_query(F.data.startswith("nopublish:"))
async def no_publish(call: CallbackQuery):
    await call.message.edit_reply_markup(reply_markup=None)
    await call.answer("Окей, не публикуем.")


# ─── /questions ───────────────────────────────────────────────────────────

@dp.message(Command("questions"))
async def cmd_questions(message: Message):
    if not await require_subscription(message):
        return
    questions = db.get_pending_questions(message.from_user.id)
    if not questions:
        await message.answer("📭 У тебя пока нет новых вопросов.")
        return
    await message.answer(f"📬 <b>Новые вопросы ({len(questions)}):</b>")
    for q in questions:
        kb = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="💬 Ответить", callback_data=f"answer:{q['id']}")],
            [InlineKeyboardButton(text="🔍 Узнать кто спросил", callback_data=f"reveal:{q['id']}")]
        ])
        await message.answer(f"❓ <i>{q['text']}</i>", reply_markup=kb)


# ─── /mylink ──────────────────────────────────────────────────────────────

@dp.message(Command("mylink"))
async def cmd_mylink(message: Message):
    if not await require_subscription(message):
        return
    db.upsert_user(message.from_user.id, message.from_user.username, message.from_user.first_name)
    link = f"https://t.me/{config.BOT_USERNAME}?start={message.from_user.id}"
    await message.answer(f"🔗 Твоя ссылка для анонимных вопросов:\n<code>{link}</code>")


# ─── /cancel ──────────────────────────────────────────────────────────────

@dp.message(Command("cancel"))
async def cmd_cancel(message: Message, state: FSMContext):
    await state.clear()
    await message.answer("❌ Действие отменено.")


# ─── Раскрытие анонимности (Telegram Stars) ───────────────────────────────

@dp.message(Command("buyreveal"))
async def cmd_buyreveal(message: Message):
    if not await require_subscription(message):
        return
    credits = db.get_reveal_credits(message.from_user.id)
    await message.answer(
        f"🔍 <b>Узнай, кто задал вопрос</b>\n\n"
        f"У тебя сейчас: <b>{credits} кредитов</b>\n\n"
        f"Каждый кредит позволяет раскрыть личность одного анонима.\n"
        f"Пакет: <b>{REVEAL_CREDITS_AMOUNT} кредитов</b> за <b>{REVEAL_PRICE_STARS} ⭐ Telegram Stars</b>",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[[
            InlineKeyboardButton(
                text=f"💳 Купить {REVEAL_CREDITS_AMOUNT} кредитов за {REVEAL_PRICE_STARS} ⭐",
                callback_data="buy_reveal_confirm"
            )
        ]])
    )


@dp.callback_query(F.data == "buy_reveal_confirm")
async def buy_reveal_invoice(call: CallbackQuery):
    await call.answer()
    await bot.send_invoice(
        chat_id=call.from_user.id,
        title=f"🔍 {REVEAL_CREDITS_AMOUNT} кредитов раскрытия",
        description=(
            f"Позволяет {REVEAL_CREDITS_AMOUNT} раз узнать, кто задал анонимный вопрос. "
            f"Кредиты начисляются сразу после оплаты."
        ),
        payload="reveal_credits",
        currency="XTR",  # Telegram Stars
        prices=[LabeledPrice(label=f"{REVEAL_CREDITS_AMOUNT} кредитов раскрытия", amount=REVEAL_PRICE_STARS)],
    )


@dp.pre_checkout_query()
async def pre_checkout(query: PreCheckoutQuery):
    await query.answer(ok=True)


@dp.message(F.successful_payment)
async def successful_payment(message: Message):
    payload = message.successful_payment.invoice_payload
    if payload == "reveal_credits":
        db.add_reveal_credits(message.from_user.id, REVEAL_CREDITS_AMOUNT)
        credits = db.get_reveal_credits(message.from_user.id)
        await message.answer(
            f"✅ <b>Оплата прошла успешно!</b>\n\n"
            f"Начислено <b>{REVEAL_CREDITS_AMOUNT} кредитов раскрытия</b>.\n"
            f"Итого у тебя: <b>{credits} кредитов</b>.\n\n"
            f"Нажми кнопку 🔍 под любым вопросом, чтобы узнать автора."
        )


@dp.callback_query(F.data.startswith("reveal:"))
async def reveal_asker(call: CallbackQuery):
    q_id = int(call.data.split(":")[1])
    question = db.get_question(q_id)

    if not question:
        await call.answer("❌ Вопрос не найден.", show_alert=True)
        return
    if question["author_id"] != call.from_user.id:
        await call.answer("⛔ Это не ваш вопрос.", show_alert=True)
        return

    credits = db.get_reveal_credits(call.from_user.id)
    if credits < 1:
        await call.answer(
            f"❌ У вас нет кредитов раскрытия.\n"
            f"Купите пакет командой /buyreveal",
            show_alert=True
        )
        return

    # Получаем данные задавшего
    asker = db.get_user(question["asker_id"])
    if not asker:
        await call.answer("❌ Пользователь не найден.", show_alert=True)
        return

    # Списываем кредит
    if not db.spend_reveal_credit(call.from_user.id):
        await call.answer("❌ Не удалось списать кредит.", show_alert=True)
        return

    credits_left = db.get_reveal_credits(call.from_user.id)
    name = asker["first_name"] or "—"
    username = f"@{asker['username']}" if asker["username"] else "username не указан"
    user_link = f'<a href="tg://user?id={asker["user_id"]}">{name}</a>'

    await call.answer()
    await call.message.answer(
        f"🔍 <b>Автор вопроса раскрыт!</b>\n\n"
        f"👤 Имя: {user_link}\n"
        f"🔗 Username: {username}\n"
        f"🆔 ID: <code>{asker['user_id']}</code>\n\n"
        f"💳 Осталось кредитов: <b>{credits_left}</b>"
    )


# ─── Админ: выдать кредиты раскрытия ─────────────────────────────────────

@dp.message(Command("givereveal"))
async def cmd_givereveal(message: Message):
    if message.from_user.id != config.ADMIN_ID:
        await message.answer("⛔ Нет доступа.")
        return

    parts = message.text.strip().split()
    # /givereveal <user_id> [amount]
    if len(parts) < 2:
        await message.answer(
            "Использование: <code>/givereveal &lt;user_id&gt; [количество]</code>\n"
            f"По умолчанию выдаётся {REVEAL_CREDITS_AMOUNT} кредитов."
        )
        return

    try:
        target_id = int(parts[1])
    except ValueError:
        await message.answer("❌ Неверный user_id.")
        return

    amount = REVEAL_CREDITS_AMOUNT
    if len(parts) >= 3:
        try:
            amount = int(parts[2])
        except ValueError:
            await message.answer("❌ Неверное количество.")
            return

    user = db.get_user(target_id)
    if not user:
        await message.answer("❌ Пользователь не найден в базе. Он должен хотя бы раз запустить бота.")
        return

    db.add_reveal_credits(target_id, amount)
    credits = db.get_reveal_credits(target_id)

    name = user["first_name"] or "—"
    username = f"@{user['username']}" if user["username"] else "нет username"
    await message.answer(
        f"✅ Выдано <b>{amount} кредитов</b> пользователю <b>{name}</b> ({username}, ID: <code>{target_id}</code>).\n"
        f"Итого у него: <b>{credits} кредитов</b>."
    )

    # Уведомляем пользователя
    try:
        await bot.send_message(
            target_id,
            f"🎁 Вам выдано <b>{amount} кредитов раскрытия</b>!\n\n"
            f"Нажмите кнопку 🔍 под любым вопросом, чтобы узнать, кто его задал.\n"
            f"Остаток кредитов: <b>{credits}</b>"
        )
    except Exception as e:
        logger.warning(f"[GIVEREVEAL] Не удалось уведомить {target_id}: {e}")
        await message.answer("⚠️ Не удалось отправить уведомление пользователю (возможно, бот заблокирован).")


# ─── Запуск ───────────────────────────────────────────────────────────────

async def main():
    db.init_db()
    logger.info("Bot started")
    await dp.start_polling(bot)

if __name__ == "__main__":
    asyncio.run(main())