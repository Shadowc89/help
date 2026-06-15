import asyncio
import json
import os
import html
import logging
from datetime import datetime, timedelta

from aiogram import Bot, Dispatcher, F
from aiogram.enums import ParseMode, ChatType, ChatMemberStatus
from aiogram.filters import Command
from aiogram.types import (
    InlineKeyboardMarkup,
    InlineKeyboardButton,
    ChatMemberUpdated,
    Message,
    CallbackQuery,
    LinkPreviewOptions,
)
from aiogram.client.default import DefaultBotProperties
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.exceptions import TelegramBadRequest, TelegramRetryAfter, TelegramAPIError
from contextlib import suppress

# ─────────────────────────────────────────────
#  الإعدادات (استخدم متغيرات البيئة!)
# ─────────────────────────────────────────────

TOKEN       = os.getenv("BOT_TOKEN", "8622176831:AAGXz-b9tMIHsVqIIS_V9ImU2bafhvL28Ks")
DEV         = int(os.getenv("DEV_ID", "8586185957"))
CHANNEL     = os.getenv("CHANNEL", "@hyper_update")
CHANNEL_URL = os.getenv("CHANNEL_URL", "https://t.me/hyper_update")
EFFECT_ID   = "5104841245755180586"
JSON_PATH   = "bot_manager.json"

logging.basicConfig(level=logging.INFO)

bot = Bot(
    token=TOKEN,
    default=DefaultBotProperties(parse_mode=ParseMode.HTML)
)
dp = Dispatcher()

# ─────────────────────────────────────────────
#  FSM States
# ─────────────────────────────────────────────
class AdminStates(StatesGroup):
    waiting_for_broadcast = State()

class BanStates(StatesGroup):
    waiting_for_user_input = State()

# ─────────────────────────────────────────────
#  قاعدة البيانات (JSON)
# ─────────────────────────────────────────────
DB_CACHE = {
    "channels": {},
    "members": {},
    "banned_users_by_channel": {},
}
DB_LOCK = asyncio.Lock()

async def init_db():
    global DB_CACHE
    if not os.path.exists(JSON_PATH):
        await _save_db_async()
    else:
        with open(JSON_PATH, "r", encoding="utf-8") as f:
            try:
                DB_CACHE = json.load(f)
            except json.JSONDecodeError:
                DB_CACHE = {"channels": {}, "members": {}, "banned_users_by_channel": {}}
    DB_CACHE.setdefault("channels", {})
    DB_CACHE.setdefault("members", {})
    DB_CACHE.setdefault("banned_users_by_channel", {})

def _save_db_sync():
    with open(JSON_PATH, "w", encoding="utf-8") as f:
        json.dump(DB_CACHE, f, ensure_ascii=False, indent=4)

async def _save_db_async():
    async with DB_LOCK:
        await asyncio.to_thread(_save_db_sync)

# ─────────────────────────────────────────────
#  دوال المساعدة
# ─────────────────────────────────────────────
async def add_chat(chat_id: int, title: str, username: str = None, adder_id: int = None):
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    DB_CACHE["channels"][str(chat_id)] = {
        "title": title,
        "username": f"@{username}" if username else "بدون يوزر",
        "adder_id": adder_id,
        "joined_at": now,
    }
    await _save_db_async()

async def remove_chat(chat_id: int):
    cid = str(chat_id)
    DB_CACHE["channels"].pop(cid, None)
    DB_CACHE["banned_users_by_channel"].pop(cid, None)
    await _save_db_async()

async def add_member(user_id: int, name: str, username: str = None):
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    DB_CACHE["members"][str(user_id)] = {
        "name": name,
        "username": f"@{username}" if username else "بدون يوزر",
        "joined_at": now,
    }
    await _save_db_async()

async def get_all_chats():
    return [
        int(cid) for cid in DB_CACHE["channels"]
        if cid.lstrip("-").isdigit()
    ]

async def get_channels_by_adder(adder_id: int):
    return [
        int(cid) for cid, info in DB_CACHE["channels"].items()
        if info.get("adder_id") == adder_id
    ]

async def get_all_members():
    return [int(uid) for uid in DB_CACHE["members"]]

def get_members_count():
    return len(DB_CACHE["members"])

def get_channels_count():
    return len(DB_CACHE["channels"])

def _get_channel_banned_map(channel_id: int):
    return DB_CACHE["banned_users_by_channel"].setdefault(str(channel_id), {})

def is_dev(user_id: int) -> bool:
    devs = DEV if isinstance(DEV, list) else [DEV]
    return user_id in devs

# ─────────────────────────────────────────────
#  رموز Premium Emoji
# ─────────────────────────────────────────────
PREMIUM_WARN_ID   = "5420323339723881652"
PREMIUM_FALSE_ID  = "5765005318610228026"
PREMIUM_TRUE_ID   = "5764701999429849874"
PREMIUM_BUSKET_ID = "6023847192060499006"

def get_warn():   return f'<tg-emoji emoji-id="{PREMIUM_WARN_ID}">⚠️</tg-emoji>'
def get_false():  return f'<tg-emoji emoji-id="{PREMIUM_FALSE_ID}">❌</tg-emoji>'
def get_true():   return f'<tg-emoji emoji-id="{PREMIUM_TRUE_ID}">✅</tg-emoji>'
def get_busket(): return f'<tg-emoji emoji-id="{PREMIUM_BUSKET_ID}">🪩</tg-emoji>'

# ─────────────────────────────────────────────
#  التحقق من الاشتراك الإجباري
# ─────────────────────────────────────────────
async def check_subscription(user_id: int, bot: Bot) -> bool:
    if not user_id:
        return True
    if is_dev(user_id):
        return True
    channels_list = CHANNEL if isinstance(CHANNEL, list) else [CHANNEL]
    allowed = [
        ChatMemberStatus.MEMBER,
        ChatMemberStatus.ADMINISTRATOR,
        ChatMemberStatus.CREATOR,
    ]
    for channel in channels_list:
        try:
            member = await bot.get_chat_member(chat_id=channel, user_id=user_id)
            if member.status not in allowed:
                return False
        except Exception as e:
            logging.error(f"Sub check error {user_id} in {channel}: {e}")
            return False
    return True

# ─────────────────────────────────────────────
#  إشعار المطور
# ─────────────────────────────────────────────
async def notify_dev(bot: Bot, user):
    users_count = get_members_count()
    name = html.escape(
        f"{user.first_name or ''} {user.last_name or ''}".strip() or "مجهول"
    )
    username = f"@{user.username}" if user.username else "غير موجود"
    user_link = (
        f"https://t.me/{user.username}"
        if user.username else f"tg://user?id={user.id}"
    )
    text = (
        f"👤 NEW USER\n\n— — — — — — — — — — — — — —\n"
        f"الاسم: <b>{name}</b>\nالآيدي: <code>{user.id}</code>\n"
        f"اليوزر: {username}\nعدد المستخدمين: <b>{users_count}</b>"
    )
    kb = InlineKeyboardMarkup(
        inline_keyboard=[[InlineKeyboardButton(text=name, url=user_link)]]
    )
    devs = DEV if isinstance(DEV, list) else [DEV]
    for d in devs:
        try:
            await bot.send_message(
                chat_id=int(d),
                text=text,
                reply_markup=kb,
                link_preview_options=LinkPreviewOptions(is_disabled=True),
            )
        except Exception:
            pass

# ─────────────────────────────────────────────
#  شاشة البداية
# ─────────────────────────────────────────────
async def _build_start_screen(
    bot: Bot, user, target_message: Message, is_callback: bool = False
):
    mention = user.mention_html()
    uid_str = str(user.id)

    # تسجيل/تحديث العضو
    if uid_str not in DB_CACHE["members"]:
        await add_member(user.id, user.first_name or "مجهول", user.username)
        await notify_dev(bot, user)
    else:
        await add_member(user.id, user.first_name or "مجهول", user.username)

    # التحقق من الاشتراك
    if not await check_subscription(user.id, bot):
        try:
            chat_data = await bot.get_chat(CHANNEL)
            channel_name = html.escape(chat_data.title)
            channel_url = (
                f"https://t.me/{chat_data.username}"
                if chat_data.username else CHANNEL_URL
            )
        except Exception:
            channel_name = "قناة التحديثات"
            channel_url = CHANNEL_URL

        kb_sub = InlineKeyboardMarkup(
            inline_keyboard=[
                [InlineKeyboardButton(text=f"{channel_name}", url=channel_url)]
            ]
        )
        text_sub = (
            f"<blockquote>{get_false()}  عـذراً {mention} .</blockquote>\n"
            f"<blockquote>{get_true()}  عـلـيـك الاشـتـراك فـي الـقـنـاة أولاً .</blockquote>\n"
            f"<blockquote>{get_busket()}  اضـغـط عـلى الـزر بـالأَسـفـل .</blockquote>"
        )
        preview = LinkPreviewOptions(is_disabled=True)

        if is_callback:
            with suppress(TelegramBadRequest):
                return await target_message.edit_text(
                    text=text_sub, reply_markup=kb_sub, link_preview_options=preview
                )
        return await target_message.answer(
            text=text_sub,
            reply_markup=kb_sub,
            link_preview_options=preview,
            message_effect_id=EFFECT_ID,
        )

    # الشاشة الرئيسية
    bot_info = await bot.get_me()
    bot_link = f"<a href='https://t.me/{bot_info.username}'>{html.escape(bot_info.first_name)}</a>"
    welcome_text = (
        f"⌯ اهلا يا : {mention}\n⌯ انا : {bot_link}\n⌯ الاصدار : 2.6\n\n"
        "<blockquote>بوت الحماية الذكي لقناتك!</blockquote>\n"
        "وظيفتي حظر أي شخص يغادر قناتك تلقائياً.\n"
        "ارفع البوت مشرفاً بصلاحية حظر المستخدمين ليعمل بشكل تلقائي."
    )
    kb_start = InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text=" أضف البوت لقناتك",
                    url=f"https://t.me/{bot_info.username}?startchannel=true",
                    icon_custom_emoji_id="5373098009640836781"
                )
            ],
            [InlineKeyboardButton(text="قنواتي", callback_data="go_my_channels", icon_custom_emoji_id="5197269100878907942")]
        ]
    )
    preview = LinkPreviewOptions(is_disabled=True)

    if is_callback:
        try:
            await target_message.edit_text(
                text=welcome_text, reply_markup=kb_start, link_preview_options=preview
            )
        except TelegramBadRequest:
            await target_message.answer(
                text=welcome_text, reply_markup=kb_start, link_preview_options=preview
            )
    else:
        await target_message.answer(
            text=welcome_text,
            reply_markup=kb_start,
            link_preview_options=preview,
            message_effect_id=EFFECT_ID,
        )

# ─────────────────────────────────────────────
#  Handlers: Start & Back
# ─────────────────────────────────────────────

@dp.message(Command("start"), F.chat.type == ChatType.PRIVATE)
async def start_handler(message: Message, state: FSMContext, bot: Bot):
    await state.clear()
    await _build_start_screen(bot, message.from_user, message, is_callback=False)

@dp.callback_query(F.data == "back_to_start")
async def back_to_start_handler(callback: CallbackQuery, state: FSMContext, bot: Bot):
    await callback.answer()
    await state.clear()
    await _build_start_screen(bot, callback.from_user, callback.message, is_callback=True)

# ─────────────────────────────────────────────
#  عرض قنواتي
# ─────────────────────────────────────────────
async def _show_my_channels(
    bot: Bot, owner_id: int, target_message: Message, is_callback: bool
):
    # القنوات المسجلة باسم هذا المستخدم
    channels = await get_channels_by_adder(owner_id)

    if not channels:
        text = "🚫 <b>عذراً!</b>\nلم تقم بإضافة البوت لأي قناة حتى الآن."
        if is_callback:
            with suppress(TelegramBadRequest):
                return await target_message.edit_text(text, reply_markup=None)
        return await target_message.answer(text, message_effect_id=EFFECT_ID)

    text = (
        "<b>لوحة تحكم قنواتك المحمية :</b>\n\n"
        "<blockquote>اختر القناة التي تريد إدارتها:</blockquote>"
    )
    keyboard_buttons = []
    for cid in channels:
        info = DB_CACHE["channels"].get(str(cid), {})
        title = html.escape(info.get("title", "قناة غير معروفة"))
        keyboard_buttons.append(
            [InlineKeyboardButton(text=f"{title}", callback_data=f"manage_{cid}", icon_custom_emoji_id="6019198310869376583")]
        )
    keyboard_buttons.append(
        [InlineKeyboardButton(text="رجوع", callback_data="back_to_start", icon_custom_emoji_id="5352759161945867747")]
    )
    kb = InlineKeyboardMarkup(inline_keyboard=keyboard_buttons)

    if is_callback:
        with suppress(TelegramBadRequest):
            await target_message.edit_text(text, reply_markup=kb)
    else:
        await target_message.answer(text, reply_markup=kb, message_effect_id=EFFECT_ID)

@dp.callback_query(F.data == "go_my_channels")
async def go_my_channels(callback: CallbackQuery, bot: Bot):
    await callback.answer()
    await _show_my_channels(
        bot, callback.from_user.id, callback.message, is_callback=True
    )

# ─────────────────────────────────────────────
#  تسجيل القنوات تلقائياً
# ─────────────────────────────────────────────
@dp.channel_post()
async def auto_register_channel(message: Message):
    cid = str(message.chat.id)
    if cid not in DB_CACHE["channels"]:
        await add_chat(
            message.chat.id, message.chat.title or "بدون عنوان", message.chat.username
        )

@dp.my_chat_member()
async def bot_added_as_admin(event: ChatMemberUpdated, bot: Bot):
    if event.chat.type not in [ChatType.CHANNEL, ChatType.SUPERGROUP, ChatType.GROUP]:
        return

    # عند إضافة/ترقية البوت
    if event.new_chat_member.status in [
        ChatMemberStatus.ADMINISTRATOR,
        ChatMemberStatus.MEMBER,
    ]:
        adder_id = event.from_user.id if event.from_user else None

        # التحقق من الاشتراك إذا كان هناك من أضاف البوت
        if adder_id and not await check_subscription(adder_id, bot):
            kb = InlineKeyboardMarkup(
                inline_keyboard=[
                    [InlineKeyboardButton(text="قناة البوت", url=CHANNEL_URL)]
                ]
            )
            reject_msg = (
                f"🚫 <b>عذراً! تم خروجي من ( {html.escape(event.chat.title or 'المحادثة')} )</b>\n\n"
                "لأنك غير مشترك في قناة التحديثات.\nاشترك أولاً ثم أضف البوت من جديد."
            )
            try:
                await bot.send_message(adder_id, text=reject_msg, reply_markup=kb)
            except Exception:
                try:
                    await bot.send_message(
                        event.chat.id,
                        "🚫 <b>لا يمكنني العمل هنا.</b>",
                        reply_markup=kb,
                    )
                except Exception:
                    pass
            try:
                await bot.leave_chat(event.chat.id)
            except Exception:
                pass
            return

        # تسجيل القناة
        await add_chat(
            event.chat.id,
            event.chat.title or "بدون عنوان",
            event.chat.username,
            adder_id,
        )
        channels_count = get_channels_count()
        channel_username = f"@{event.chat.username}" if event.chat.username else "خاصة"

        # إشعار المطور
        devs = DEV if isinstance(DEV, list) else [DEV]
        notify_text = (
            f" <b>إشعار إضافة قناة جديدة!</b>\n\n"
            f"— — — — — — — — — — — — — — —\n"
            f" <b>الاسم:</b> {html.escape(event.chat.title or 'بدون عنوان')}\n\n"
            f" <b>بواسطة:</b> {event.from_user.mention_html() if event.from_user else 'مجهول'}\n\n"
            f" <b>الآيدي:</b> <code>{event.chat.id}</code>\n\n"
            f" <b>اليوزر:</b> {channel_username}\n\n"
            f" <b>عدد القنوات:</b> {channels_count}"
        )
        kb_buttons = []
        if event.chat.username:
            kb_buttons.append(
                [
                    InlineKeyboardButton(
                        text=event.chat.title or "القناة",
                        url=f"https://t.me/{event.chat.username}",
                    )
                ]
            )
        kb = InlineKeyboardMarkup(inline_keyboard=kb_buttons) if kb_buttons else None
        for d in devs:
            try:
                await bot.send_message(chat_id=int(d), text=notify_text, reply_markup=kb)
            except Exception:
                pass

    # عند إزالة/طرد البوت
    elif event.new_chat_member.status in [
        ChatMemberStatus.LEFT,
        ChatMemberStatus.KICKED,
    ]:
        await remove_chat(event.chat.id)
        return

    # رسالة ترحيب عند الترقية لمشرف
    if event.new_chat_member.status == ChatMemberStatus.ADMINISTRATOR:
        bot_info = await bot.get_me()
        try:
            chat = await bot.get_chat(CHANNEL)
            ch_username = chat.username or "hyper_update"
            ch_name = html.escape(chat.title)
        except Exception:
            ch_name = "قناة التحديثات"
            ch_username = "hyper_update"

        welcome_msg = (
            f"❪ تم تفعيل : <a href='https://t.me/{bot_info.username}'>{html.escape(bot_info.first_name)}</a> ❫\n\n"
            "<blockquote>أنا الآن أحمي القناة من المغادرين تلقائياً.</blockquote>\n"
            f"{get_warn()} يرجى متابعة قناة التحديثات:\n"
        )
        kb = InlineKeyboardMarkup(
            inline_keyboard=[
                [
                    InlineKeyboardButton(
                        text=f"{ch_name}", url=f"https://t.me/{ch_username}"
                    )
                ]
            ]
        )
        try:
            await bot.send_message(
                chat_id=event.chat.id,
                text=welcome_msg,
                reply_markup=kb,
                link_preview_options=LinkPreviewOptions(is_disabled=True),
            )
        except Exception:
            pass

# ─────────────────────────────────────────────
#  حذف الرسائل بعد تأخير
# ─────────────────────────────────────────────
async def delete_message_later(bot: Bot, chat_id: int, message_id: int, delay: int):
    await asyncio.sleep(delay)
    try:
        await bot.delete_message(chat_id=chat_id, message_id=message_id)
    except Exception:
        pass

# ─────────────────────────────────────────────
#  معالج مغادرة الأعضاء + حماية القناة الرئيسية
# ─────────────────────────────────────────────
@dp.chat_member()
async def combined_chat_member_handler(event: ChatMemberUpdated, bot: Bot):
    channel_identifier = CHANNEL.replace("@", "")
    is_main_channel = (
        (event.chat.username and event.chat.username.lower() == channel_identifier.lower())
        or str(event.chat.id) == CHANNEL
    )

    # إذا كان القناة الرئيسية (قناة الاشتراك)
    if is_main_channel:
        if event.new_chat_member.status in [
            ChatMemberStatus.LEFT,
            ChatMemberStatus.KICKED,
        ]:
            leaver_id = event.new_chat_member.user.id
            protected = await get_channels_by_adder(leaver_id)
            for chat_id in protected:
                try:
                    chat_info = await bot.get_chat(chat_id)
                    title = html.escape(chat_info.title or "القناة المحمية")
                except Exception:
                    title = "القناة المحمية"
                kb = InlineKeyboardMarkup(
                    inline_keyboard=[
                        [InlineKeyboardButton(text="قناة البوت", url=CHANNEL_URL)]
                    ]
                )
                try:
                    await bot.send_message(
                        leaver_id,
                        f"🚫 <b>عذراً!</b> تم إيقاف الحماية ومغادرتي من {title}\n"
                        "لأنك ألغيت اشتراكك من قناة البوت الرسمية.",
                        reply_markup=kb,
                    )
                except Exception:
                    pass
                try:
                    await bot.leave_chat(chat_id)
                except Exception:
                    pass
                await remove_chat(chat_id)
        return

    # فقط القنوات (ليس المجموعات)
    if event.chat.type != ChatType.CHANNEL:
        return

    user = event.new_chat_member.user
    if is_dev(user.id):
        return

    # حظر المغادر
    if (
        event.old_chat_member.status
        in [ChatMemberStatus.MEMBER, ChatMemberStatus.ADMINISTRATOR]
        and event.new_chat_member.status == ChatMemberStatus.LEFT
    ):
        try:
            await bot.ban_chat_member(chat_id=event.chat.id, user_id=user.id)
            mention = user.mention_html()
            text_msg = (
                f"<b>انـت مـطـرود يـعـسـل {mention}</b>\n\n"
                "<blockquote>القناة دي «للكبار فقط» عقلياً، "
                "واضح إنك دخلت المكان الغلط.. باي باي يا شاطر!</blockquote>\n\n"
            )
            kb = InlineKeyboardMarkup(
                inline_keyboard=[
                    [
                        InlineKeyboardButton(
                            text=f"{user.first_name or 'مستخدم'}",
                            url=f"tg://user?id={user.id}",
                            icon_custom_emoji_id="5253997827788385948"
                        )
                    ]
                ]
            )
            sent = await bot.send_message(
                chat_id=event.chat.id,
                text=text_msg,
                reply_markup=kb,
                link_preview_options=LinkPreviewOptions(is_disabled=True),
            )
            asyncio.create_task(
                delete_message_later(bot, sent.chat.id, sent.message_id, 6)
            )
        except Exception as e:
            logging.error(f"Ban Error in {event.chat.id}: {e}")

# ─────────────────────────────────────────────
#  إدارة القنوات (لوحة التحكم)
# ─────────────────────────────────────────────

@dp.callback_query(F.data.startswith("manage_"))
async def manage_single_channel(callback: CallbackQuery, bot: Bot):
    owner_id = callback.from_user.id
    channel_id = int(callback.data.split("_", 1)[1])
    channels = await get_channels_by_adder(owner_id)

    if channel_id not in channels:
        return await callback.answer(
            "لم تعد تملك صلاحية على هذه القناة.", show_alert=True
        )

    info = DB_CACHE["channels"].get(str(channel_id), {})
    title = html.escape(info.get("title", "قناة غير معروفة"))
    username = info.get("username", "بدون يوزر")
    text = (
        f"<b>إدارة القناة:</b> {title}\n\n— — — — — — — — — — — —\n"
        f"<b>اليوزر:</b> {username}\n<b>الآيدي:</b> <code>{channel_id}</code>\n\n"
        "<blockquote>اختر ما تريد:</blockquote>"
    )
    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="إدارة المحظورين",
                    callback_data=f"ban_manage_{channel_id}",
                    icon_custom_emoji_id="5154458546204575572"
                )
            ],
            [InlineKeyboardButton(text="رجوع", callback_data="go_my_channels", icon_custom_emoji_id="5352759161945867747")],
        ]
    )
    await callback.message.edit_text(text, reply_markup=kb)

@dp.callback_query(F.data.startswith("ban_manage_"))
async def ban_manage_menu(callback: CallbackQuery, bot: Bot):
    owner_id = callback.from_user.id
    channel_id = int(callback.data.split("_", 2)[2])
    channels = await get_channels_by_adder(owner_id)

    if channel_id not in channels:
        return await callback.answer(
            "لم تعد تملك صلاحية على هذه القناة.", show_alert=True
        )

    info = DB_CACHE["channels"].get(str(channel_id), {})
    title = html.escape(info.get("title", "قناة غير معروفة"))
    banned_map = _get_channel_banned_map(channel_id)
    text = (
        f"<b>إدارة الحظر في:</b> {title}\n\n— — — — — — — — — — — —\n"
        f"المحظورون المسجلون: <b>{len(banned_map)}</b>\n\nاختر إجراء:"
    )
    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="عرض المحظورين",
                    callback_data=f"ban_list_{channel_id}",
                    icon_custom_emoji_id="5197269100878907942"
                )
            ],
            [
                InlineKeyboardButton(
                    text="حظر عضو جديد", callback_data=f"ban_pick_{channel_id}",
                    icon_custom_emoji_id="5120734308377560728"
                )
            ],
            [InlineKeyboardButton(text="رجوع", callback_data=f"manage_{channel_id}", icon_custom_emoji_id="5352759161945867747")],
        ]
    )
    await callback.message.edit_text(text, reply_markup=kb)

# ─────────────────────────────────────────────
#  اختيار عضو للحظر (يدوي)
# ─────────────────────────────────────────────
@dp.callback_query(F.data.startswith("ban_pick_"))
async def ban_pick_member(callback: CallbackQuery, state: FSMContext, bot: Bot):
    await callback.answer()
    owner_id = callback.from_user.id
    channel_id = int(callback.data.split("_", 2)[2])
    channels = await get_channels_by_adder(owner_id)

    if channel_id not in channels:
        return await callback.answer(
            "لم تعد تملك صلاحية على هذه القناة.", show_alert=True
        )

    info = DB_CACHE["channels"].get(str(channel_id), {})
    title = html.escape(info.get("title", "قناة غير معروفة"))

    await state.set_state(BanStates.waiting_for_user_input)
    await state.update_data(ban_channel_id=channel_id)

    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="إلغاء", callback_data=f"ban_manage_{channel_id}")]
        ]
    )
    await callback.message.edit_text(
        f"<b>حظر عضو في:</b> {title}\n"
        f"— — — — — — — — — — — —\n\n"
        f"✍️ أرسل <b>الـ ID</b> أو <b>اليوزرنيم</b> للمستخدم الذي تريد حظره:\n\n"
        f"<blockquote>مثال بالـ ID : <code>123456789</code>\n"
        f"مثال باليوزر : <code>@username</code></blockquote>",
        reply_markup=kb,
    )

# ─────────────────────────────────────────────
#  تنفيذ الحظر اليدوي
# ─────────────────────────────────────────────
@dp.message(BanStates.waiting_for_user_input, F.chat.type == ChatType.PRIVATE)
async def ban_execute(message: Message, state: FSMContext, bot: Bot):
    data = await state.get_data()
    channel_id = data.get("ban_channel_id")
    owner_id = message.from_user.id

    channels = await get_channels_by_adder(owner_id)
    if not channel_id or channel_id not in channels:
        await state.clear()
        return await message.reply("انتهت الجلسة. ابدأ من جديد.")

    user_input = message.text.strip()
    devs = DEV if isinstance(DEV, list) else [DEV]

    target_id = None
    target_name = None

    try:
        if user_input.lstrip("-").isdigit():
            target_id = int(user_input)
        else:
            username_clean = user_input.lstrip("@")
            # ملاحظة: get_chat قد لا يعمل للمستخدمين الذين لم يتفاعلوا مع البوت
            user_obj = await bot.get_chat(f"@{username_clean}")
            target_id = user_obj.id
            target_name = html.escape(user_obj.first_name or username_clean)
    except Exception:
        return await message.reply(
            "⚠️ <b>لم يتم العثور على هذا المستخدم.</b>\n"
            "تأكد من صحة الـ ID أو اليوزرنيم وأرسل مجدداً.",
            reply_markup=InlineKeyboardMarkup(
                inline_keyboard=[
                    [
                        InlineKeyboardButton(
                            text="إلغاء", callback_data=f"ban_manage_{channel_id}",
                            icon_custom_emoji_id="5395695537687123235"
                        )
                    ]
                ]
            ),
        )

    if target_id in devs:
        await state.clear()
        return await message.reply("لا يمكنك حظر المطور.")

    await state.clear()

    try:
        await bot.ban_chat_member(chat_id=channel_id, user_id=target_id)
        _get_channel_banned_map(channel_id)[str(target_id)] = {
            "reason": "حظر يدوي",
            "by": owner_id,
            "at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        }
        await _save_db_async()

        if not target_name:
            try:
                u = await bot.get_chat(target_id)
                target_name = html.escape(u.first_name or str(target_id))
            except Exception:
                target_name = str(target_id)

        mention = f"<a href='tg://user?id={target_id}'>{target_name}</a>"
        msg = f"✅ تم حظر {mention} — (<code>{target_id}</code>) بنجاح!"
    except Exception as e:
        msg = f"❌ فشل الحظر: <code>{e}</code>"

    info = DB_CACHE["channels"].get(str(channel_id), {})
    ch_title = html.escape(info.get("title", "قناة غير معروفة"))
    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="عرض المحظورين", callback_data=f"ban_list_{channel_id}",
                    icon_custom_emoji_id="5197269100878907942"
                )
            ],
            [
                InlineKeyboardButton(
                    text="🔙 رجوع", callback_data=f"ban_manage_{channel_id}", icon_custom_emoji_id="5352759161945867747"
                )
            ],
        ]
    )
    await message.reply(f"<b>قناة:</b> {ch_title}\n\n{msg}", reply_markup=kb)

# ─────────────────────────────────────────────
#  قائمة المحظورين + إلغاء الحظر
# ─────────────────────────────────────────────
@dp.callback_query(F.data.startswith("ban_list_"))
async def ban_list_menu(callback: CallbackQuery, bot: Bot):
    owner_id = callback.from_user.id
    channel_id = int(callback.data.split("_", 2)[2])
    channels = await get_channels_by_adder(owner_id)

    if channel_id not in channels:
        return await callback.answer(
            "لم تعد تملك صلاحية على هذه القناة.", show_alert=True
        )

    info = DB_CACHE["channels"].get(str(channel_id), {})
    title = html.escape(info.get("title", "قناة غير معروفة"))
    banned_map = _get_channel_banned_map(channel_id)

    if not banned_map:
        kb = InlineKeyboardMarkup(
            inline_keyboard=[
                [
                    InlineKeyboardButton(
                        text="حظر عضو جديد", callback_data=f"ban_pick_{channel_id}",
                        icon_custom_emoji_id="5120734308377560728"
                    )
                ],
                [
                    InlineKeyboardButton(
                        text="رجوع", callback_data=f"ban_manage_{channel_id}", icon_custom_emoji_id="5352759161945867747"
                    )
                ],
            ]
        )
        return await callback.message.edit_text(
            f"<b>لا يوجد محظورين مسجلين</b> في {title}.", reply_markup=kb
        )

    items = list(banned_map.items())[:20]
    keyboard = []
    for uid_str, _ in items:
        keyboard.append(
            [
                InlineKeyboardButton(
                    text=f"🔓 إلغاء حظر: {uid_str}",
                    callback_data=f"unban_do_{channel_id}_{uid_str}",
                )
            ]
        )
    keyboard.append(
        [InlineKeyboardButton(text="🔙 رجوع", callback_data=f"ban_manage_{channel_id}")]
    )
    await callback.message.edit_text(
        f"<b>المحظورون في:</b> {title}\n— — — — — — — — — — — —\n"
        "<blockquote>اضغط على الزر لإلغاء الحظر:</blockquote>",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=keyboard),
    )

@dp.callback_query(F.data.startswith("unban_do_"))
async def unban_do(callback: CallbackQuery, bot: Bot):
    owner_id = callback.from_user.id
    parts = callback.data.split("_")
    channel_id = int(parts[2])
    target_id = int(parts[3])
    channels = await get_channels_by_adder(owner_id)

    if channel_id not in channels:
        return await callback.answer(
            "لم تعد تملك صلاحية على هذه القناة.", show_alert=True
        )

    await callback.answer("جارٍ إلغاء الحظر...")
    try:
        await bot.unban_chat_member(chat_id=channel_id, user_id=target_id)
        _get_channel_banned_map(channel_id).pop(str(target_id), None)
        await _save_db_async()
        msg = f"✅ تم إلغاء حظر العضو <code>{target_id}</code>!"
    except Exception as e:
        msg = f"❌ فشل إلغاء الحظر: <code>{e}</code>"

    info = DB_CACHE["channels"].get(str(channel_id), {})
    title = html.escape(info.get("title", "قناة غير معروفة"))
    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="عرض المحظورين", callback_data=f"ban_list_{channel_id}",
                    icon_custom_emoji_id="5197269100878907942"
                )
            ],
            [
                InlineKeyboardButton(
                    text="رجوع", callback_data=f"ban_manage_{channel_id}", icon_custom_emoji_id="5352759161945867747"
                )
            ],
        ]
    )
    await callback.message.edit_text(f"<b>قناة:</b> {title}\n\n{msg}", reply_markup=kb)

# ─────────────────────────────────────────────
#  الإذاعة (Broadcast)
# ─────────────────────────────────────────────
@dp.message(F.text.regexp(r"^(/?اذاعة|/?اذاعه)"))
async def easy_broadcast_cmd(message: Message, state: FSMContext, bot: Bot):
    if not is_dev(message.from_user.id):
        return
    if not message.reply_to_message:
        return await message.reply(
            "⚠️ رد على الرسالة اللي عايز تذيعها واكتب اذاعة\n"
            "لو عايز تضيف زر اكتب: اذاعة اسم الزر - الرابط"
        )

    msg_to_copy = message.reply_to_message
    btn_name, btn_url = None, None
    text_parts = message.text.split(" ", 1)
    if len(text_parts) > 1 and "-" in text_parts[1]:
        try:
            btn_name, btn_url = [x.strip() for x in text_parts[1].split("-", 1)]
        except ValueError:
            return await message.reply(
                "تنسيق الزر غير صحيح. استخدم: اسم الزر - الرابط"
            )

    await state.update_data(
        bc_msg_id=msg_to_copy.message_id,
        bc_from_chat_id=msg_to_copy.chat.id,
        bc_btn_name=btn_name,
        bc_btn_url=btn_url,
    )
    markup = InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="📢 إذاعة للمستخدمين", callback_data="bc_users"
                )
            ],
            [
                InlineKeyboardButton(
                    text="📣 إذاعة للقنوات", callback_data="bc_channels"
                )
            ],
            [InlineKeyboardButton(text="❌ إلغاء", callback_data="bc_cancel")],
        ]
    )
    await message.reply(
        "<blockquote>حدد نوع الإذاعة:</blockquote>",
        reply_markup=markup,
        link_preview_options=LinkPreviewOptions(is_disabled=True),
    )

@dp.callback_query(F.data.startswith("bc_"))
async def process_broadcast_choice(callback: CallbackQuery, state: FSMContext, bot: Bot):
    action = callback.data.split("_")[1]
    if action == "cancel":
        await state.clear()
        await callback.message.edit_text("تم إلغاء الإذاعة ❌")
        return await callback.answer()

    data = await state.get_data()
    msg_id = data.get("bc_msg_id")
    from_chat_id = data.get("bc_from_chat_id")
    if not msg_id:
        return await callback.answer("حدث خطأ، أعد المحاولة.", show_alert=True)

    btn_name = data.get("bc_btn_name")
    btn_url = data.get("bc_btn_url")
    kwargs = {}
    if btn_name and btn_url:
        kwargs["reply_markup"] = InlineKeyboardMarkup(
            inline_keyboard=[[InlineKeyboardButton(text=btn_name, url=btn_url)]]
        )

    if action == "users":
        targets = await get_all_members()
        target_name = "المستخدمين"
    elif action == "channels":
        targets = await get_all_chats()
        target_name = "القنوات"
    else:
        return

    if not targets:
        await callback.message.edit_text(f"⚠️ مفيش {target_name} متسجلين!")
        return await callback.answer()

    await callback.answer("بدأت الإذاعة...")
    status = await callback.message.edit_text(
        f"جاري الإذاعة لـ {len(targets)} {target_name}..."
    )
    success = failed = 0
    for target_id in targets:
        try:
            await bot.copy_message(
                chat_id=target_id,
                from_chat_id=from_chat_id,
                message_id=msg_id,
                **kwargs,
            )
            success += 1
            await asyncio.sleep(0.05)
        except TelegramRetryAfter as e:
            await asyncio.sleep(e.retry_after)
            try:
                await bot.copy_message(
                    chat_id=target_id,
                    from_chat_id=from_chat_id,
                    message_id=msg_id,
                    **kwargs,
                )
                success += 1
            except TelegramAPIError:
                failed += 1
        except Exception:
            failed += 1

    await state.clear()
    await status.edit_text(
        f"📣 تمت الإذاعة ({target_name})!\n\n"
        f"✅ وصلت لـ: {success}\n"
        f"❌ فشلت لـ: {failed}\n"
        f"📊 الإجمالي: {len(targets)}"
    )

# ─────────────────────────────────────────────
#  الإحصائيات
# ─────────────────────────────────────────────
@dp.message(F.text.regexp(r"^(/?الاحصائيات|/?stats)"))
async def show_bot_stats(message: Message):
    if not is_dev(message.from_user.id):
        return
    await message.reply(
        f"📊 <b>إحصائيات البوت</b>\n\n— — — — — — — — — — — —\n"
        f"👤 إجمالي الأعضاء: <b>{get_members_count()}</b>\n"
        f"📣 إجمالي القنوات: <b>{get_channels_count()}</b>\n"
    )

# ─────────────────────────────────────────────
#  أوامر الحظر النصية
# ─────────────────────────────────────────────
@dp.message(F.text.startswith("/ban_ch"), F.chat.type == ChatType.PRIVATE)
async def ban_from_single_channel(message: Message, bot: Bot):
    owner_id = message.from_user.id
    args = message.text.split()
    if len(args) < 3:
        return await message.reply(
            "استخدم:\n<code>/ban_ch [آيدي_القناة] [آيدي_العضو]</code>"
        )
    try:
        channel_id = int(args[1])
        target_id = int(args[2])
    except ValueError:
        return await message.reply("الرجاء استخدام أرقام صحيحة.")

    channels = await get_channels_by_adder(owner_id)
    if channel_id not in channels:
        return await message.reply("لا تملك صلاحية على هذه القناة.")

    devs = DEV if isinstance(DEV, list) else [DEV]
    if target_id in devs:
        return await message.reply("لا يمكنك حظر المطور.")

    try:
        await bot.ban_chat_member(chat_id=channel_id, user_id=target_id)
        _get_channel_banned_map(channel_id)[str(target_id)] = {
            "reason": "أمر نصي",
            "by": owner_id,
            "at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        }
        await _save_db_async()
        await message.reply(f"✅ تم حظر <code>{target_id}</code> بنجاح.")
    except Exception:
        await message.reply("❌ فشل الحظر. تأكد من صلاحيات البوت.")

# ─────────────────────────────────────────────
#  الإعلانات التلقائية (Auto Ads)
# ─────────────────────────────────────────────

async def auto_ads_broadcaster(bot: Bot):
    bot_info = await bot.get_me()
    ad_text = (
        "<blockquote>هل تعاني من المغادرين المتكررين في قناتك؟\n"
        "دع الذكاء الاصطناعي يتولى حماية مجتمعك بصمت وقوة.</blockquote>\n\n"
        "⌯ <b>هايبر</b> هو أسرع بوت لحظر المغادرين تلقائياً.\n"
        "⌯ حماية على مدار الساعة بدون أي تدخل منك.\n\n"
        "<blockquote><b>ارفع البوت مشرف في قناتك الآن.</b></blockquote>"
    )
    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="أضف البوت لقناتك",
                    url=f"https://t.me/{bot_info.username}?startchannel=true"
                )
            ],
            [InlineKeyboardButton(text="قناة البوت", url=CHANNEL_URL)]
        ]
    )

    while True:
        now = datetime.now()
        target_10am = now.replace(hour=10, minute=0, second=0, microsecond=0)
        target_midnight = now.replace(
            hour=0, minute=0, second=0, microsecond=0
        ) + timedelta(days=1)

        if now < target_10am:
            wait_seconds = (target_10am - now).total_seconds()
        else:
            wait_seconds = (target_midnight - now).total_seconds()

        await asyncio.sleep(wait_seconds)

        for chat_id in await get_all_chats():
            try:
                await bot.send_message(
                    chat_id=chat_id,
                    text=ad_text,
                    reply_markup=kb,
                    link_preview_options=LinkPreviewOptions(is_disabled=True),
                )
                await asyncio.sleep(0.1)
            except TelegramAPIError:
                pass
            except Exception:
                pass

# ─────────────────────────────────────────────
#  التشغيل
# ─────────────────────────────────────────────

async def main():
    await init_db()
    print("🔥 HYPER IS RUNNING...")
    asyncio.create_task(auto_ads_broadcaster(bot))
    await bot.delete_webhook(drop_pending_updates=True)
    await dp.start_polling(
        bot,
        allowed_updates=[
            "message",
            "callback_query",
            "chat_member",
            "my_chat_member",
            "channel_post",
        ],
    )

if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        print("Bot Stopped.")