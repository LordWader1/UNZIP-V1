import asyncio
from urllib.parse import urlparse
from pyrogram import Client, filters
from pyrogram.enums import ParseMode
from pyrogram.errors import FloodWait, MessageNotModified
from pyrogram.types import CallbackQuery, Message
import config
import database
from keyboards.menus import (
    admin_antibypass_menu,
    admin_autodelete_menu,
    admin_cancel_menu,
    admin_cooldown_menu,
    admin_free_limit_menu,
    admin_free_maxsize_menu,
    admin_fsub_menu,
    admin_menu,
    admin_prem_days_menu,
    admin_premium_menu,
    admin_result_ad_menu,
    admin_short_duration_menu,
    admin_shortener_menu,
    admin_time_limits_menu,
    admin_user_ad_menu,
)
from utils.force_sub import verify_channel_setup
from utils.helpers import format_duration, format_free_limit, parse_duration
from utils.shortener import get_shortlink

# Stores active multi-step input state per admin user ID
ADMIN_STATES: dict[int, str] = {}


def is_admin(user_id: int) -> bool:
    return user_id in config.ADMIN_IDS


async def _safe_edit(message: Message, text: str, reply_markup=None):
    try:
        await message.edit_text(text, reply_markup=reply_markup)
    except MessageNotModified:
        pass


async def _render_admin_home_text() -> str:
    settings = await database.get_settings()
    fsub_status = (
        f"✅ Enabled (`{settings['force_sub_channel']}`)"
        if settings.get("force_sub_enabled") and settings.get("force_sub_channel")
        else "❌ Disabled"
    )
    user_ad_status = (
        f"✅ {format_duration(settings.get('user_auto_delete_time', 300))}"
        if settings.get("user_auto_delete_enabled", True)
        else "❌ Disabled"
    )
    ad_status = (
        f"✅ {format_duration(settings.get('auto_delete_time', 43200))}"
        if settings.get("auto_delete_enabled", True)
        else "❌ Disabled"
    )
    cooldown = format_duration(settings.get("free_cooldown_seconds", 0))
    free_limit = format_free_limit(settings.get("free_daily_limit", config.FREE_DAILY_LIMIT))
    short_status = (
        f"✅ Enabled ({format_duration(settings.get('verify_duration_seconds', 43200))})"
        if settings.get("shortener_enabled") and settings.get("shortener_url") and settings.get("shortener_api")
        else "❌ Disabled"
    )
    ab_status = (
        f"✅ Min {settings.get('min_verify_seconds', 25)}s / {settings.get('max_bypass_strikes', 5)} strikes"
        if settings.get("anti_bypass_enabled", True)
        else "❌ Disabled"
    )

    return (
        "👑 **Admin Panel**\n\n"
        f"**Free Daily Limit:** {free_limit}\n"
        f"**Free Max File Size:** {settings.get('free_max_file_size_mb', config.MAX_FILE_SIZE_MB)} MB\n"
        f"**Free Cooldown:** {cooldown}\n"
        f"**Force Subscribe:** {fsub_status}\n"
        f"**Shortener Verify:** {short_status}\n"
        f"**Anti-Bypass:** {ab_status}\n"
        f"**User ZIP Auto-Delete:** {user_ad_status}\n"
        f"**Result Files Auto-Delete:** {ad_status}\n"
        f"**Default Premium Days:** {settings.get('premium_default_days', config.PREMIUM_DEFAULT_DAYS)} days"
    )


async def _render_free_limit_text(settings: dict) -> str:
    free_limit = format_free_limit(settings.get("free_daily_limit", config.FREE_DAILY_LIMIT))
    max_size = settings.get("free_max_file_size_mb", config.MAX_FILE_SIZE_MB)
    cooldown = format_duration(settings.get("free_cooldown_seconds", 0))
    return (
        "🆓 **Free User Limits**\n\n"
        f"**Daily ZIP Limit:** {free_limit}\n"
        f"**Max File Size:** {max_size} MB\n"
        f"**Cooldown Between ZIPs:** {cooldown}\n\n"
        "Select a preset below or enter a custom value:"
    )


async def _render_fsub_text(settings: dict) -> str:
    enabled = "✅ Enabled" if settings.get("force_sub_enabled") else "❌ Disabled"
    channel = settings.get("force_sub_channel") or "Not Set"
    invite = settings.get("force_sub_invite_link") or "Auto / Not Set"
    return (
        "📢 **Force Subscribe Settings**\n\n"
        f"**Status:** {enabled}\n"
        f"**Channel / Group:** `{channel}`\n"
        f"**Invite Link:** {invite}\n\n"
        "Note: Make sure the bot is an **Administrator** in the target channel."
    )


async def _render_autodelete_text(settings: dict) -> str:
    user_en = "✅ Enabled" if settings.get("user_auto_delete_enabled", True) else "❌ Disabled"
    user_delay = format_duration(settings.get("user_auto_delete_time", 300))
    result_en = "✅ Enabled" if settings.get("auto_delete_enabled", True) else "❌ Disabled"
    result_delay = format_duration(settings.get("auto_delete_time", 43200))
    return (
        "🗑 **Auto-Delete Files Settings**\n\n"
        f"👤 **User Sent Input ZIP:** {user_en} ({user_delay})\n"
        f"📤 **Extracted Result Files:** {result_en} ({result_delay})\n\n"
        "• User input files are deleted from bot chat after the input delay once downloaded.\n"
        "• Extracted media files are deleted after the result delay once the task completes."
    )


async def _render_time_limits_text(settings: dict) -> str:
    user_ad_status = "Enabled" if settings.get("user_auto_delete_enabled", True) else "Disabled"
    user_ad_delay = format_duration(settings.get("user_auto_delete_time", 300))
    ad_status = "Enabled" if settings.get("auto_delete_enabled", True) else "Disabled"
    ad_delay = format_duration(settings.get("auto_delete_time", 43200))
    cooldown = format_duration(settings.get("free_cooldown_seconds", 0))
    verify_dur = format_duration(settings.get("verify_duration_seconds", 43200))
    prem_days = settings.get("premium_default_days", config.PREMIUM_DEFAULT_DAYS)
    return (
        "⏱ **Time Limits Management**\n\n"
        f"👤 **User Input Delete:** {user_ad_delay} ({user_ad_status})\n"
        f"📤 **Result Files Delete:** {ad_delay} ({ad_status})\n"
        f"⏳ **Free User Cooldown:** {cooldown}\n"
        f"🔗 **Token Access Duration:** {verify_dur}\n"
        f"💎 **Default Premium Duration:** {prem_days} days\n\n"
        "Choose a time limit to configure:"
    )


def _mask_secret(secret: str | None) -> str:
    if not secret:
        return "Not Set"
    if len(secret) <= 8:
        return "*" * len(secret)
    return f"{secret[:4]}****{secret[-4:]}"


async def _render_shortener_text(settings: dict) -> str:
    enabled = "✅ Enabled" if settings.get("shortener_enabled") else "❌ Disabled"
    site = settings.get("shortener_url") or "Not Set"
    api = _mask_secret(settings.get("shortener_api"))
    duration = format_duration(settings.get("verify_duration_seconds", 43200))
    tutorial = settings.get("verify_tutorial_url") or "Not Set"
    return (
        "🔗 **Shortener & Token Verification**\n\n"
        f"**Status:** {enabled}\n"
        f"**Shortener Site:** `{site}`\n"
        f"**API Key:** `{api}`\n"
        f"**Access Duration:** {duration}\n"
        f"**Tutorial Link:** {tutorial}\n\n"
        "Free users must verify via your shortlink once per access duration. "
        "Tip: Set Free Daily Limit to Unlimited (`-1`) if verified users should get unlimited extractions during this period."
    )


async def _render_cooldown_text(settings: dict) -> str:
    cooldown = format_duration(settings.get("free_cooldown_seconds", 0))
    return (
        "⏳ **Free User Cooldown Time**\n\n"
        f"**Current Cooldown:** {cooldown}\n\n"
        "Minimum wait time required between ZIP requests for free users:"
    )


async def _render_antibypass_text(settings: dict) -> str:
    enabled = "✅ Enabled" if settings.get("anti_bypass_enabled", True) else "❌ Disabled"
    min_sec = settings.get("min_verify_seconds", 25)
    max_strikes = settings.get("max_bypass_strikes", 5)
    stats = await database.get_stats()
    return (
        "🛡 **Anti-Bypass & Ban Management**\n\n"
        f"**Status:** {enabled}\n"
        f"**Min Verification Time:** {min_sec} seconds\n"
        f"**Auto-Ban Threshold:** {max_strikes} bypass attempts\n"
        f"**Banned Users:** {stats['banned_users']}\n\n"
        "If a user completes the shortlink faster than the minimum time, the token is rejected, "
        "a warning + new link are sent (without revealing remaining chances), and the user is banned on reaching the threshold.\n\n"
        "Commands: `/ban <user_id> [reason]` and `/unban <user_id>`"
    )


async def _run_broadcast(client: Client, status_msg: Message, source_message: Message | None = None, text_msg: str | None = None):
    user_ids = [doc["_id"] async for doc in database.users_col.find({}, {"_id": 1})]
    success = 0
    failed = 0

    for uid in user_ids:
        try:
            if source_message is not None:
                await source_message.copy(uid)
            else:
                await client.send_message(uid, text_msg)
            success += 1
        except FloodWait as e:
            await asyncio.sleep(e.value)
            try:
                if source_message is not None:
                    await source_message.copy(uid)
                else:
                    await client.send_message(uid, text_msg)
                success += 1
            except Exception:
                failed += 1
        except Exception:
            failed += 1

    try:
        await status_msg.edit_text(
            f"✅ **Broadcast Completed!**\n\nSent: {success}\nFailed: {failed}"
        )
    except Exception:
        pass


def _is_valid_http_url(url: str) -> bool:
    if not url or any(ch.isspace() for ch in url):
        return False
    try:
        parsed = urlparse(url)
    except ValueError:
        return False
    return parsed.scheme in ("http", "https") and bool(parsed.netloc)


# ---------------- Commands ---------------- #

@Client.on_message(filters.command("admin") & filters.private)
async def admin_panel(client: Client, message: Message):
    if not message.from_user or not is_admin(message.from_user.id):
        return await message.reply("⛔️ Unauthorized access.")
    ADMIN_STATES.pop(message.from_user.id, None)
    await message.reply(await _render_admin_home_text(), reply_markup=admin_menu())


@Client.on_message(filters.command("addpremium") & filters.private)
async def add_premium(client: Client, message: Message):
    if not message.from_user or not is_admin(message.from_user.id):
        return
    try:
        args = message.text.split()
        user_id = int(args[1])
        settings = await database.get_settings()
        default_days = settings.get("premium_default_days", config.PREMIUM_DEFAULT_DAYS)
        days = int(args[2]) if len(args) > 2 else default_days
        if days <= 0 or days > 36500:
            return await message.reply("❌ Days must be between 1 and 36500.")
        await database.make_premium(user_id, days)
        await message.reply(f"✅ User `{user_id}` has been granted premium for {days} days.")
    except Exception:
        await message.reply("Usage: `/addpremium <user_id> [days]`")


@Client.on_message(filters.command("removepremium") & filters.private)
async def remove_premium_cmd(client: Client, message: Message):
    if not message.from_user or not is_admin(message.from_user.id):
        return
    try:
        args = message.text.split()
        user_id = int(args[1])
        await database.remove_premium(user_id)
        await message.reply(f"✅ Premium membership removed for user `{user_id}`.")
    except Exception:
        await message.reply("Usage: `/removepremium <user_id>`")


@Client.on_message(filters.command("ban") & filters.private)
async def ban_user_cmd(client: Client, message: Message):
    if not message.from_user or not is_admin(message.from_user.id):
        return
    try:
        parts = message.text.split(None, 2)
        target_id = int(parts[1])
        if is_admin(target_id):
            return await message.reply("❌ Cannot ban an administrator.")
        reason = parts[2] if len(parts) > 2 else "Banned by administrator"
        await database.ban_user(target_id, reason)
        await message.reply(
            f"🚫 User {target_id} has been banned.\nReason: {reason}",
            parse_mode=ParseMode.DISABLED,
        )
    except Exception:
        await message.reply("Usage: `/ban <user_id> [reason]`")


@Client.on_message(filters.command("unban") & filters.private)
async def unban_user_cmd(client: Client, message: Message):
    if not message.from_user or not is_admin(message.from_user.id):
        return
    try:
        args = message.text.split()
        target_id = int(args[1])
        await database.unban_user(target_id)
        await message.reply(f"✅ User `{target_id}` has been unbanned (bypass strikes reset to 0).")
    except Exception:
        await message.reply("Usage: `/unban <user_id>`")


@Client.on_message(filters.command("broadcast") & filters.private)
async def broadcast_msg(client: Client, message: Message):
    if not message.from_user or not is_admin(message.from_user.id):
        return

    if message.reply_to_message:
        status = await message.reply("📢 Broadcasting replied message...")
        return await _run_broadcast(client, status, source_message=message.reply_to_message)

    raw_text = message.text or message.caption or ""
    parts = raw_text.split(None, 1)
    if len(parts) < 2:
        return await message.reply("Usage: `/broadcast <your message>` or reply to any message with `/broadcast`")

    b_msg = parts[1]
    status = await message.reply("📢 Broadcasting message...")
    await _run_broadcast(client, status, text_msg=b_msg)


# ---------------- Main Admin Navigation ---------------- #

@Client.on_callback_query(filters.regex(r"^admin_back$"))
async def admin_back_cb(client: Client, callback: CallbackQuery):
    if not is_admin(callback.from_user.id):
        return await callback.answer("⛔️ Unauthorized.", show_alert=True)
    ADMIN_STATES.pop(callback.from_user.id, None)
    await _safe_edit(callback.message, await _render_admin_home_text(), reply_markup=admin_menu())
    await callback.answer()


@Client.on_callback_query(filters.regex(r"^admin_stats$"))
async def admin_stats(client: Client, callback: CallbackQuery):
    if not is_admin(callback.from_user.id):
        return await callback.answer("⛔️ Unauthorized.", show_alert=True)
    ADMIN_STATES.pop(callback.from_user.id, None)
    stats = await database.get_stats()
    text = (
        "📊 **Bot Statistics**\n\n"
        f"👥 **Total Users:** {stats['total_users']}\n"
        f"💎 **Premium Users:** {stats['premium_users']}\n"
        f"🆓 **Free Users:** {stats['free_users']}\n"
        f"🚫 **Banned Users:** {stats['banned_users']}\n"
        f"🗜 **Total ZIPs Processed:** {stats['total_zips']}"
    )
    await _safe_edit(callback.message, text, reply_markup=admin_menu())
    await callback.answer()


@Client.on_callback_query(filters.regex(r"^admin_cancel:(.+)$"))
async def admin_cancel_cb(client: Client, callback: CallbackQuery):
    if not is_admin(callback.from_user.id):
        return await callback.answer("⛔️ Unauthorized.", show_alert=True)
    ADMIN_STATES.pop(callback.from_user.id, None)
    target = callback.matches[0].group(1)
    settings = await database.get_settings()

    if target == "admin_free_limit":
        await _safe_edit(callback.message, await _render_free_limit_text(settings), reply_markup=admin_free_limit_menu(settings))
    elif target == "admin_free_maxsize":
        text = f"📦 **Free User Max File Size**\n\n**Current Limit:** {settings.get('free_max_file_size_mb', config.MAX_FILE_SIZE_MB)} MB"
        await _safe_edit(callback.message, text, reply_markup=admin_free_maxsize_menu(settings))
    elif target == "admin_fsub":
        await _safe_edit(callback.message, await _render_fsub_text(settings), reply_markup=admin_fsub_menu(settings))
    elif target == "admin_autodelete":
        await _safe_edit(callback.message, await _render_autodelete_text(settings), reply_markup=admin_autodelete_menu(settings))
    elif target == "admin_user_ad_menu":
        delay = format_duration(settings.get("user_auto_delete_time", 300))
        await _safe_edit(
            callback.message,
            f"👤 **User Sent ZIP Auto-Delete Time**\n\n**Current Delay:** {delay}",
            reply_markup=admin_user_ad_menu(settings),
        )
    elif target == "admin_result_ad_menu":
        delay = format_duration(settings.get("auto_delete_time", 43200))
        await _safe_edit(
            callback.message,
            f"📤 **Extracted Result Files Auto-Delete Time**\n\n**Current Delay:** {delay}",
            reply_markup=admin_result_ad_menu(settings),
        )
    elif target == "admin_time_limits":
        await _safe_edit(callback.message, await _render_time_limits_text(settings), reply_markup=admin_time_limits_menu())
    elif target == "admin_cooldown_menu":
        await _safe_edit(callback.message, await _render_cooldown_text(settings), reply_markup=admin_cooldown_menu(settings))
    elif target == "admin_shortener":
        await _safe_edit(callback.message, await _render_shortener_text(settings), reply_markup=admin_shortener_menu(settings))
    elif target == "admin_antibypass":
        await _safe_edit(callback.message, await _render_antibypass_text(settings), reply_markup=admin_antibypass_menu(settings))
    elif target == "admin_short_duration":
        dur = format_duration(settings.get("verify_duration_seconds", 43200))
        await _safe_edit(
            callback.message,
            f"⏱ **Token Access Duration**\n\n**Current Duration:** {dur}",
            reply_markup=admin_short_duration_menu(settings),
        )
    elif target == "admin_prem_days_custom":
        days = settings.get("premium_default_days", config.PREMIUM_DEFAULT_DAYS)
        await _safe_edit(
            callback.message,
            f"💎 **Default Premium Duration**\n\n**Current Default:** {days} days",
            reply_markup=admin_prem_days_menu(settings),
        )
    elif target == "admin_premium":
        await _safe_edit(callback.message, "💎 **Premium Management**", reply_markup=admin_premium_menu())
    else:
        await _safe_edit(callback.message, await _render_admin_home_text(), reply_markup=admin_menu())
    await callback.answer("Cancelled.")


# ---------------- Free User Limits ---------------- #

@Client.on_callback_query(filters.regex(r"^admin_free_limit$"))
async def admin_free_limit_cb(client: Client, callback: CallbackQuery):
    if not is_admin(callback.from_user.id):
        return await callback.answer("⛔️ Unauthorized.", show_alert=True)
    ADMIN_STATES.pop(callback.from_user.id, None)
    settings = await database.get_settings()
    await _safe_edit(callback.message, await _render_free_limit_text(settings), reply_markup=admin_free_limit_menu(settings))
    await callback.answer()


@Client.on_callback_query(filters.regex(r"^admin_set_free_limit:(-?\d+)$"))
async def admin_set_free_limit_cb(client: Client, callback: CallbackQuery):
    if not is_admin(callback.from_user.id):
        return await callback.answer("⛔️ Unauthorized.", show_alert=True)
    new_limit = int(callback.matches[0].group(1))
    settings = await database.update_settings(free_daily_limit=new_limit)
    await _safe_edit(callback.message, await _render_free_limit_text(settings), reply_markup=admin_free_limit_menu(settings))
    await callback.answer(f"Free daily limit set to: {format_free_limit(new_limit)}")


@Client.on_callback_query(filters.regex(r"^admin_free_limit_custom$"))
async def admin_free_limit_custom_cb(client: Client, callback: CallbackQuery):
    if not is_admin(callback.from_user.id):
        return await callback.answer("⛔️ Unauthorized.", show_alert=True)
    ADMIN_STATES[callback.from_user.id] = "free_limit_custom"
    await _safe_edit(
        callback.message,
        "✏️ **Set Custom Free Daily Limit**\n\n"
        "Send a whole number:\n"
        "• `5` → 5 ZIPs per day\n"
        "• `0` → Disable free extractions\n"
        "• `-1` → Unlimited for free users",
        reply_markup=admin_cancel_menu("admin_free_limit"),
    )
    await callback.answer()


@Client.on_callback_query(filters.regex(r"^admin_free_maxsize$"))
async def admin_free_maxsize_cb(client: Client, callback: CallbackQuery):
    if not is_admin(callback.from_user.id):
        return await callback.answer("⛔️ Unauthorized.", show_alert=True)
    settings = await database.get_settings()
    max_mb = settings.get("free_max_file_size_mb", config.MAX_FILE_SIZE_MB)
    await _safe_edit(
        callback.message,
        f"📦 **Free User Max File Size**\n\n**Current Limit:** {max_mb} MB\n\nSelect a preset or enter a custom limit in MB:",
        reply_markup=admin_free_maxsize_menu(settings),
    )
    await callback.answer()


@Client.on_callback_query(filters.regex(r"^admin_set_maxsize:(\d+)$"))
async def admin_set_maxsize_cb(client: Client, callback: CallbackQuery):
    if not is_admin(callback.from_user.id):
        return await callback.answer("⛔️ Unauthorized.", show_alert=True)
    size_mb = int(callback.matches[0].group(1))
    settings = await database.update_settings(free_max_file_size_mb=size_mb)
    await _safe_edit(
        callback.message,
        f"📦 **Free User Max File Size**\n\n**Current Limit:** {size_mb} MB\n\nSelect a preset or enter a custom limit in MB:",
        reply_markup=admin_free_maxsize_menu(settings),
    )
    await callback.answer(f"Free max file size set to {size_mb} MB")


@Client.on_callback_query(filters.regex(r"^admin_free_maxsize_custom$"))
async def admin_free_maxsize_custom_cb(client: Client, callback: CallbackQuery):
    if not is_admin(callback.from_user.id):
        return await callback.answer("⛔️ Unauthorized.", show_alert=True)
    ADMIN_STATES[callback.from_user.id] = "free_maxsize_custom"
    await _safe_edit(
        callback.message,
        "✏️ **Set Custom Free Max File Size (MB)**\n\nSend a number between `1` and `2000` (in MB):",
        reply_markup=admin_cancel_menu("admin_free_maxsize"),
    )
    await callback.answer()


@Client.on_callback_query(filters.regex(r"^admin_reset_quotas$"))
async def admin_reset_quotas_cb(client: Client, callback: CallbackQuery):
    if not is_admin(callback.from_user.id):
        return await callback.answer("⛔️ Unauthorized.", show_alert=True)
    count = await database.reset_all_free_quotas()
    await callback.answer(f"🔄 Reset today's quota & cooldown for {count} free user(s).", show_alert=True)


# ---------------- Force Subscribe ---------------- #

@Client.on_callback_query(filters.regex(r"^admin_fsub$"))
async def admin_fsub_cb(client: Client, callback: CallbackQuery):
    if not is_admin(callback.from_user.id):
        return await callback.answer("⛔️ Unauthorized.", show_alert=True)
    ADMIN_STATES.pop(callback.from_user.id, None)
    settings = await database.get_settings()
    await _safe_edit(callback.message, await _render_fsub_text(settings), reply_markup=admin_fsub_menu(settings))
    await callback.answer()


@Client.on_callback_query(filters.regex(r"^admin_fsub_toggle$"))
async def admin_fsub_toggle_cb(client: Client, callback: CallbackQuery):
    if not is_admin(callback.from_user.id):
        return await callback.answer("⛔️ Unauthorized.", show_alert=True)
    settings = await database.get_settings()
    if not settings.get("force_sub_enabled") and not settings.get("force_sub_channel"):
        return await callback.answer("⚠️ Please set a Force Subscribe channel first!", show_alert=True)
    new_val = not settings.get("force_sub_enabled", False)
    settings = await database.update_settings(force_sub_enabled=new_val)
    await _safe_edit(callback.message, await _render_fsub_text(settings), reply_markup=admin_fsub_menu(settings))
    await callback.answer(f"Force Subscribe {'Enabled' if new_val else 'Disabled'}")


@Client.on_callback_query(filters.regex(r"^admin_fsub_set_channel$"))
async def admin_fsub_set_channel_cb(client: Client, callback: CallbackQuery):
    if not is_admin(callback.from_user.id):
        return await callback.answer("⛔️ Unauthorized.", show_alert=True)
    ADMIN_STATES[callback.from_user.id] = "fsub_channel"
    await _safe_edit(
        callback.message,
        "📢 **Set Force Subscribe Channel**\n\n"
        "Send one of the following:\n"
        "• Channel `@username` (e.g. `@mychannel`)\n"
        "• Channel ID (e.g. `-1001234567890`)\n"
        "• Or **forward a message** from that channel here\n\n"
        "⚠️ Make sure the bot is an **Admin** in the channel first!",
        reply_markup=admin_cancel_menu("admin_fsub"),
    )
    await callback.answer()


@Client.on_callback_query(filters.regex(r"^admin_fsub_set_link$"))
async def admin_fsub_set_link_cb(client: Client, callback: CallbackQuery):
    if not is_admin(callback.from_user.id):
        return await callback.answer("⛔️ Unauthorized.", show_alert=True)
    settings = await database.get_settings()
    if not settings.get("force_sub_channel"):
        return await callback.answer("⚠️ Please set a channel first!", show_alert=True)
    ADMIN_STATES[callback.from_user.id] = "fsub_link"
    await _safe_edit(
        callback.message,
        "🔗 **Set Custom Invite Link**\n\nSend the invite URL (e.g. `https://t.me/+AbCdEfGhIjKl`):",
        reply_markup=admin_cancel_menu("admin_fsub"),
    )
    await callback.answer()


@Client.on_callback_query(filters.regex(r"^admin_fsub_clear$"))
async def admin_fsub_clear_cb(client: Client, callback: CallbackQuery):
    if not is_admin(callback.from_user.id):
        return await callback.answer("⛔️ Unauthorized.", show_alert=True)
    settings = await database.update_settings(
        force_sub_enabled=False,
        force_sub_channel=None,
        force_sub_invite_link=None,
    )
    await _safe_edit(callback.message, await _render_fsub_text(settings), reply_markup=admin_fsub_menu(settings))
    await callback.answer("Force Subscribe channel cleared & disabled.")


# ---------------- Auto-Delete & Time Limits ---------------- #

@Client.on_callback_query(filters.regex(r"^admin_autodelete$"))
async def admin_autodelete_cb(client: Client, callback: CallbackQuery):
    if not is_admin(callback.from_user.id):
        return await callback.answer("⛔️ Unauthorized.", show_alert=True)
    ADMIN_STATES.pop(callback.from_user.id, None)
    settings = await database.get_settings()
    await _safe_edit(callback.message, await _render_autodelete_text(settings), reply_markup=admin_autodelete_menu(settings))
    await callback.answer()


@Client.on_callback_query(filters.regex(r"^admin_autodelete_toggle$"))
async def admin_autodelete_toggle_cb(client: Client, callback: CallbackQuery):
    if not is_admin(callback.from_user.id):
        return await callback.answer("⛔️ Unauthorized.", show_alert=True)
    settings = await database.get_settings()
    new_val = not settings.get("auto_delete_enabled", True)
    settings = await database.update_settings(auto_delete_enabled=new_val)
    await _safe_edit(callback.message, await _render_autodelete_text(settings), reply_markup=admin_autodelete_menu(settings))
    await callback.answer(f"Result Files Auto-Delete {'Enabled' if new_val else 'Disabled'}")


@Client.on_callback_query(filters.regex(r"^admin_user_ad_toggle$"))
async def admin_user_ad_toggle_cb(client: Client, callback: CallbackQuery):
    if not is_admin(callback.from_user.id):
        return await callback.answer("⛔️ Unauthorized.", show_alert=True)
    settings = await database.get_settings()
    new_val = not settings.get("user_auto_delete_enabled", True)
    settings = await database.update_settings(user_auto_delete_enabled=new_val)
    await _safe_edit(callback.message, await _render_autodelete_text(settings), reply_markup=admin_autodelete_menu(settings))
    await callback.answer(f"User Input ZIP Auto-Delete {'Enabled' if new_val else 'Disabled'}")


@Client.on_callback_query(filters.regex(r"^admin_ad_disable_all$"))
async def admin_ad_disable_all_cb(client: Client, callback: CallbackQuery):
    if not is_admin(callback.from_user.id):
        return await callback.answer("⛔️ Unauthorized.", show_alert=True)
    settings = await database.update_settings(auto_delete_enabled=False, user_auto_delete_enabled=False)
    await _safe_edit(callback.message, await _render_autodelete_text(settings), reply_markup=admin_autodelete_menu(settings))
    await callback.answer("All Auto-Delete features turned OFF.")


@Client.on_callback_query(filters.regex(r"^admin_ad_enable_all$"))
async def admin_ad_enable_all_cb(client: Client, callback: CallbackQuery):
    if not is_admin(callback.from_user.id):
        return await callback.answer("⛔️ Unauthorized.", show_alert=True)
    settings = await database.update_settings(auto_delete_enabled=True, user_auto_delete_enabled=True)
    await _safe_edit(callback.message, await _render_autodelete_text(settings), reply_markup=admin_autodelete_menu(settings))
    await callback.answer("All Auto-Delete features turned ON.")


@Client.on_callback_query(filters.regex(r"^admin_user_ad_menu$"))
async def admin_user_ad_menu_cb(client: Client, callback: CallbackQuery):
    if not is_admin(callback.from_user.id):
        return await callback.answer("⛔️ Unauthorized.", show_alert=True)
    ADMIN_STATES.pop(callback.from_user.id, None)
    settings = await database.get_settings()
    delay = format_duration(settings.get("user_auto_delete_time", 300))
    await _safe_edit(
        callback.message,
        f"👤 **User Sent ZIP Auto-Delete Time**\n\n**Current Delay:** {delay}\n\n"
        "Time after download before the user's uploaded ZIP/split files are deleted from bot chat:",
        reply_markup=admin_user_ad_menu(settings),
    )
    await callback.answer()


@Client.on_callback_query(filters.regex(r"^admin_user_ad_time:(\d+)$"))
async def admin_user_ad_time_cb(client: Client, callback: CallbackQuery):
    if not is_admin(callback.from_user.id):
        return await callback.answer("⛔️ Unauthorized.", show_alert=True)
    seconds = int(callback.matches[0].group(1))
    settings = await database.update_settings(user_auto_delete_time=seconds)
    delay = format_duration(seconds)
    await _safe_edit(
        callback.message,
        f"👤 **User Sent ZIP Auto-Delete Time**\n\n**Current Delay:** {delay}\n\n"
        "Time after download before the user's uploaded ZIP/split files are deleted from bot chat:",
        reply_markup=admin_user_ad_menu(settings),
    )
    await callback.answer(f"User ZIP delete time set to {delay}")


@Client.on_callback_query(filters.regex(r"^admin_user_ad_time_custom$"))
async def admin_user_ad_time_custom_cb(client: Client, callback: CallbackQuery):
    if not is_admin(callback.from_user.id):
        return await callback.answer("⛔️ Unauthorized.", show_alert=True)
    ADMIN_STATES[callback.from_user.id] = "user_ad_time_custom"
    await _safe_edit(
        callback.message,
        "✏️ **Set Custom User ZIP Delete Time**\n\n"
        "Send the delay duration (minimum `10s`):\n"
        "Examples: `1m`, `5m`, `15m`, `1h`, or `300` (seconds)",
        reply_markup=admin_cancel_menu("admin_user_ad_menu"),
    )
    await callback.answer()


@Client.on_callback_query(filters.regex(r"^admin_result_ad_menu$"))
async def admin_result_ad_menu_cb(client: Client, callback: CallbackQuery):
    if not is_admin(callback.from_user.id):
        return await callback.answer("⛔️ Unauthorized.", show_alert=True)
    ADMIN_STATES.pop(callback.from_user.id, None)
    settings = await database.get_settings()
    delay = format_duration(settings.get("auto_delete_time", 43200))
    await _safe_edit(
        callback.message,
        f"📤 **Extracted Result Files Auto-Delete Time**\n\n**Current Delay:** {delay}\n\n"
        "Time after task completion before extracted media files are deleted from bot chat:",
        reply_markup=admin_result_ad_menu(settings),
    )
    await callback.answer()


@Client.on_callback_query(filters.regex(r"^admin_ad_time:(\d+)$"))
async def admin_ad_time_cb(client: Client, callback: CallbackQuery):
    if not is_admin(callback.from_user.id):
        return await callback.answer("⛔️ Unauthorized.", show_alert=True)
    seconds = int(callback.matches[0].group(1))
    settings = await database.update_settings(auto_delete_time=seconds)
    delay = format_duration(seconds)
    await _safe_edit(
        callback.message,
        f"📤 **Extracted Result Files Auto-Delete Time**\n\n**Current Delay:** {delay}\n\n"
        "Time after task completion before extracted media files are deleted from bot chat:",
        reply_markup=admin_result_ad_menu(settings),
    )
    await callback.answer(f"Result files delete time set to {delay}")


@Client.on_callback_query(filters.regex(r"^admin_ad_time_custom$"))
async def admin_ad_time_custom_cb(client: Client, callback: CallbackQuery):
    if not is_admin(callback.from_user.id):
        return await callback.answer("⛔️ Unauthorized.", show_alert=True)
    ADMIN_STATES[callback.from_user.id] = "ad_time_custom"
    await _safe_edit(
        callback.message,
        "✏️ **Set Custom Result Files Delete Time**\n\n"
        "Send the delay duration (minimum `5s`, max `47h` due to Telegram limit):\n"
        "Examples: `5m`, `1h`, `12h`, `24h`, or `43200` (seconds)",
        reply_markup=admin_cancel_menu("admin_result_ad_menu"),
    )
    await callback.answer()


@Client.on_callback_query(filters.regex(r"^admin_time_limits$"))
async def admin_time_limits_cb(client: Client, callback: CallbackQuery):
    if not is_admin(callback.from_user.id):
        return await callback.answer("⛔️ Unauthorized.", show_alert=True)
    ADMIN_STATES.pop(callback.from_user.id, None)
    settings = await database.get_settings()
    await _safe_edit(callback.message, await _render_time_limits_text(settings), reply_markup=admin_time_limits_menu())
    await callback.answer()


@Client.on_callback_query(filters.regex(r"^admin_cooldown_menu$"))
async def admin_cooldown_menu_cb(client: Client, callback: CallbackQuery):
    if not is_admin(callback.from_user.id):
        return await callback.answer("⛔️ Unauthorized.", show_alert=True)
    settings = await database.get_settings()
    await _safe_edit(callback.message, await _render_cooldown_text(settings), reply_markup=admin_cooldown_menu(settings))
    await callback.answer()


@Client.on_callback_query(filters.regex(r"^admin_cd_time:(\d+)$"))
async def admin_cd_time_cb(client: Client, callback: CallbackQuery):
    if not is_admin(callback.from_user.id):
        return await callback.answer("⛔️ Unauthorized.", show_alert=True)
    seconds = int(callback.matches[0].group(1))
    settings = await database.update_settings(free_cooldown_seconds=seconds)
    await _safe_edit(callback.message, await _render_cooldown_text(settings), reply_markup=admin_cooldown_menu(settings))
    await callback.answer(f"Free cooldown set to {format_duration(seconds)}")


@Client.on_callback_query(filters.regex(r"^admin_cd_time_custom$"))
async def admin_cd_time_custom_cb(client: Client, callback: CallbackQuery):
    if not is_admin(callback.from_user.id):
        return await callback.answer("⛔️ Unauthorized.", show_alert=True)
    ADMIN_STATES[callback.from_user.id] = "cd_time_custom"
    await _safe_edit(
        callback.message,
        "✏️ **Set Custom Free Cooldown Time**\n\n"
        "Send a duration (`0` to disable):\n"
        "Examples: `0`, `30s`, `2m`, `1h`",
        reply_markup=admin_cancel_menu("admin_cooldown_menu"),
    )
    await callback.answer()


@Client.on_callback_query(filters.regex(r"^admin_prem_days_custom$"))
async def admin_prem_days_custom_cb(client: Client, callback: CallbackQuery):
    if not is_admin(callback.from_user.id):
        return await callback.answer("⛔️ Unauthorized.", show_alert=True)
    ADMIN_STATES.pop(callback.from_user.id, None)
    settings = await database.get_settings()
    days = settings.get("premium_default_days", config.PREMIUM_DEFAULT_DAYS)
    await _safe_edit(
        callback.message,
        f"💎 **Default Premium Duration**\n\n**Current Default:** {days} days\n\nSelect a preset or enter custom days:",
        reply_markup=admin_prem_days_menu(settings),
    )
    await callback.answer()


@Client.on_callback_query(filters.regex(r"^admin_prem_days:(\d+)$"))
async def admin_prem_days_set_cb(client: Client, callback: CallbackQuery):
    if not is_admin(callback.from_user.id):
        return await callback.answer("⛔️ Unauthorized.", show_alert=True)
    days = int(callback.matches[0].group(1))
    settings = await database.update_settings(premium_default_days=days)
    await _safe_edit(
        callback.message,
        f"💎 **Default Premium Duration**\n\n**Current Default:** {days} days\n\nSelect a preset or enter custom days:",
        reply_markup=admin_prem_days_menu(settings),
    )
    await callback.answer(f"Default premium duration set to {days} days")


@Client.on_callback_query(filters.regex(r"^admin_prem_days_input$"))
async def admin_prem_days_input_cb(client: Client, callback: CallbackQuery):
    if not is_admin(callback.from_user.id):
        return await callback.answer("⛔️ Unauthorized.", show_alert=True)
    ADMIN_STATES[callback.from_user.id] = "prem_days_custom"
    await _safe_edit(
        callback.message,
        "💎 **Set Custom Default Premium Duration**\n\nSend the number of days (e.g. `30`, `60`, `90`, `365`):",
        reply_markup=admin_cancel_menu("admin_prem_days_custom"),
    )
    await callback.answer()


# ---------------- Premium & Broadcast Buttons ---------------- #

@Client.on_callback_query(filters.regex(r"^admin_premium$"))
async def admin_premium_cb(client: Client, callback: CallbackQuery):
    if not is_admin(callback.from_user.id):
        return await callback.answer("⛔️ Unauthorized.", show_alert=True)
    ADMIN_STATES.pop(callback.from_user.id, None)
    settings = await database.get_settings()
    stats = await database.get_stats()
    text = (
        "💎 **Premium User Management**\n\n"
        f"**Active Premium Users:** {stats['premium_users']}\n"
        f"**Default Duration:** {settings.get('premium_default_days', config.PREMIUM_DEFAULT_DAYS)} days\n\n"
        "You can also use `/addpremium <user_id> [days]` and `/removepremium <user_id>`."
    )
    await _safe_edit(callback.message, text, reply_markup=admin_premium_menu())
    await callback.answer()


@Client.on_callback_query(filters.regex(r"^admin_prem_add$"))
async def admin_prem_add_cb(client: Client, callback: CallbackQuery):
    if not is_admin(callback.from_user.id):
        return await callback.answer("⛔️ Unauthorized.", show_alert=True)
    ADMIN_STATES[callback.from_user.id] = "prem_add"
    settings = await database.get_settings()
    default_days = settings.get("premium_default_days", config.PREMIUM_DEFAULT_DAYS)
    await _safe_edit(
        callback.message,
        "➕ **Add Premium User (Ad-Free & Unlimited)**\n\n"
        f"Send `<user_id>` or `<user_id> <days>` (defaults to {default_days} days).\n"
        "Examples: `123456789 30` or `123456789 60` or `123456789 90`",
        reply_markup=admin_cancel_menu("admin_premium"),
    )
    await callback.answer()


@Client.on_callback_query(filters.regex(r"^admin_prem_remove$"))
async def admin_prem_remove_cb(client: Client, callback: CallbackQuery):
    if not is_admin(callback.from_user.id):
        return await callback.answer("⛔️ Unauthorized.", show_alert=True)
    ADMIN_STATES[callback.from_user.id] = "prem_remove"
    await _safe_edit(
        callback.message,
        "➖ **Remove Premium User**\n\nSend the `<user_id>` to remove premium from:",
        reply_markup=admin_cancel_menu("admin_premium"),
    )
    await callback.answer()


@Client.on_callback_query(filters.regex(r"^admin_broadcast$"))
async def admin_broadcast_cb(client: Client, callback: CallbackQuery):
    if not is_admin(callback.from_user.id):
        return await callback.answer("⛔️ Unauthorized.", show_alert=True)
    ADMIN_STATES[callback.from_user.id] = "broadcast"
    await _safe_edit(
        callback.message,
        "📣 **Broadcast Message**\n\nSend the message (text, photo, video, or document) you want to broadcast to all users:",
        reply_markup=admin_cancel_menu("admin_back"),
    )
    await callback.answer()


# ---------------- Shortener & Token Verification ---------------- #

@Client.on_callback_query(filters.regex(r"^admin_shortener$"))
async def admin_shortener_cb(client: Client, callback: CallbackQuery):
    if not is_admin(callback.from_user.id):
        return await callback.answer("⛔️ Unauthorized.", show_alert=True)
    ADMIN_STATES.pop(callback.from_user.id, None)
    settings = await database.get_settings()
    await _safe_edit(callback.message, await _render_shortener_text(settings), reply_markup=admin_shortener_menu(settings))
    await callback.answer()


@Client.on_callback_query(filters.regex(r"^admin_short_toggle$"))
async def admin_short_toggle_cb(client: Client, callback: CallbackQuery):
    if not is_admin(callback.from_user.id):
        return await callback.answer("⛔️ Unauthorized.", show_alert=True)
    settings = await database.get_settings()
    if not settings.get("shortener_enabled"):
        if not settings.get("shortener_url") or not settings.get("shortener_api"):
            return await callback.answer("⚠️ Set Shortener Site and API Key first!", show_alert=True)
    new_val = not settings.get("shortener_enabled", False)
    settings = await database.update_settings(shortener_enabled=new_val)
    await _safe_edit(callback.message, await _render_shortener_text(settings), reply_markup=admin_shortener_menu(settings))
    await callback.answer(f"Shortener Verification {'Enabled' if new_val else 'Disabled'}")


@Client.on_callback_query(filters.regex(r"^admin_short_set_url$"))
async def admin_short_set_url_cb(client: Client, callback: CallbackQuery):
    if not is_admin(callback.from_user.id):
        return await callback.answer("⛔️ Unauthorized.", show_alert=True)
    ADMIN_STATES[callback.from_user.id] = "short_url"
    await _safe_edit(
        callback.message,
        "🌐 **Set Shortener Website / Domain**\n\n"
        "Send your shortener domain or API base URL:\n"
        "Examples: `shrinkme.io`, `https://gplinks.co`, or `https://yoursite.com/api`",
        reply_markup=admin_cancel_menu("admin_shortener"),
    )
    await callback.answer()


@Client.on_callback_query(filters.regex(r"^admin_short_set_api$"))
async def admin_short_set_api_cb(client: Client, callback: CallbackQuery):
    if not is_admin(callback.from_user.id):
        return await callback.answer("⛔️ Unauthorized.", show_alert=True)
    ADMIN_STATES[callback.from_user.id] = "short_api"
    await _safe_edit(
        callback.message,
        "🔑 **Set Shortener API Key**\n\nSend the API token/key from your shortener website account:",
        reply_markup=admin_cancel_menu("admin_shortener"),
    )
    await callback.answer()


@Client.on_callback_query(filters.regex(r"^admin_short_duration$"))
async def admin_short_duration_cb(client: Client, callback: CallbackQuery):
    if not is_admin(callback.from_user.id):
        return await callback.answer("⛔️ Unauthorized.", show_alert=True)
    ADMIN_STATES.pop(callback.from_user.id, None)
    settings = await database.get_settings()
    dur = format_duration(settings.get("verify_duration_seconds", 43200))
    await _safe_edit(
        callback.message,
        f"⏱ **Token Access Duration**\n\n**Current Duration:** {dur}\n\n"
        "How long a user keeps access after verifying via your shortener:",
        reply_markup=admin_short_duration_menu(settings),
    )
    await callback.answer()


@Client.on_callback_query(filters.regex(r"^admin_short_dur:(\d+)$"))
async def admin_short_dur_set_cb(client: Client, callback: CallbackQuery):
    if not is_admin(callback.from_user.id):
        return await callback.answer("⛔️ Unauthorized.", show_alert=True)
    seconds = int(callback.matches[0].group(1))
    settings = await database.update_settings(verify_duration_seconds=seconds)
    dur = format_duration(seconds)
    await _safe_edit(
        callback.message,
        f"⏱ **Token Access Duration**\n\n**Current Duration:** {dur}\n\n"
        "How long a user keeps access after verifying via your shortener:",
        reply_markup=admin_short_duration_menu(settings),
    )
    await callback.answer(f"Access duration set to {dur}")


@Client.on_callback_query(filters.regex(r"^admin_short_dur_custom$"))
async def admin_short_dur_custom_cb(client: Client, callback: CallbackQuery):
    if not is_admin(callback.from_user.id):
        return await callback.answer("⛔️ Unauthorized.", show_alert=True)
    ADMIN_STATES[callback.from_user.id] = "short_dur_custom"
    await _safe_edit(
        callback.message,
        "✏️ **Set Custom Token Access Duration**\n\n"
        "Send a duration (minimum `1m`):\n"
        "Examples: `6h`, `12h`, `24h`, `30m`, or `43200` (seconds)",
        reply_markup=admin_cancel_menu("admin_short_duration"),
    )
    await callback.answer()


@Client.on_callback_query(filters.regex(r"^admin_short_set_tutorial$"))
async def admin_short_set_tutorial_cb(client: Client, callback: CallbackQuery):
    if not is_admin(callback.from_user.id):
        return await callback.answer("⛔️ Unauthorized.", show_alert=True)
    ADMIN_STATES[callback.from_user.id] = "short_tutorial"
    await _safe_edit(
        callback.message,
        "📺 **Set How-to-Verify Tutorial Link**\n\n"
        "Send a URL (Telegram post or YouTube video) explaining how to pass your shortener:",
        reply_markup=admin_cancel_menu("admin_shortener"),
    )
    await callback.answer()


@Client.on_callback_query(filters.regex(r"^admin_short_clear_tutorial$"))
async def admin_short_clear_tutorial_cb(client: Client, callback: CallbackQuery):
    if not is_admin(callback.from_user.id):
        return await callback.answer("⛔️ Unauthorized.", show_alert=True)
    settings = await database.update_settings(verify_tutorial_url=None)
    await _safe_edit(callback.message, await _render_shortener_text(settings), reply_markup=admin_shortener_menu(settings))
    await callback.answer("Tutorial link cleared.")


@Client.on_callback_query(filters.regex(r"^admin_short_reset_tokens$"))
async def admin_short_reset_tokens_cb(client: Client, callback: CallbackQuery):
    if not is_admin(callback.from_user.id):
        return await callback.answer("⛔️ Unauthorized.", show_alert=True)
    count = await database.reset_all_verify_tokens()
    await callback.answer(f"🔄 Cleared active access tokens for {count} user(s).", show_alert=True)


@Client.on_callback_query(filters.regex(r"^admin_short_clear$"))
async def admin_short_clear_cb(client: Client, callback: CallbackQuery):
    if not is_admin(callback.from_user.id):
        return await callback.answer("⛔️ Unauthorized.", show_alert=True)
    settings = await database.update_settings(
        shortener_enabled=False,
        shortener_url=None,
        shortener_api=None,
        verify_tutorial_url=None,
    )
    await _safe_edit(callback.message, await _render_shortener_text(settings), reply_markup=admin_shortener_menu(settings))
    await callback.answer("Shortener settings cleared & disabled.")


@Client.on_callback_query(filters.regex(r"^admin_short_test$"))
async def admin_short_test_cb(client: Client, callback: CallbackQuery):
    if not is_admin(callback.from_user.id):
        return await callback.answer("⛔️ Unauthorized.", show_alert=True)
    settings = await database.get_settings()
    site = settings.get("shortener_url")
    api_key = settings.get("shortener_api")
    if not site or not api_key:
        return await callback.answer("⚠️ Set both Shortener Site and API Key first!", show_alert=True)

    await callback.answer("Testing shortener API...")
    me = getattr(client, "me", None) or await client.get_me()
    test_url = f"https://t.me/{me.username}?start=test"
    ok, result = await get_shortlink(site, api_key, test_url)
    if ok:
        await callback.message.reply(
            f"✅ Shortener Test Passed!\n\nGenerated URL:\n{result}",
            parse_mode=ParseMode.DISABLED,
        )
    else:
        await callback.message.reply(
            f"❌ Shortener Test Failed:\n{str(result)[:3500]}",
            parse_mode=ParseMode.DISABLED,
        )


# ---------------- Anti-Bypass & Ban Controls ---------------- #

@Client.on_callback_query(filters.regex(r"^admin_antibypass$"))
async def admin_antibypass_cb(client: Client, callback: CallbackQuery):
    if not is_admin(callback.from_user.id):
        return await callback.answer("⛔️ Unauthorized.", show_alert=True)
    ADMIN_STATES.pop(callback.from_user.id, None)
    settings = await database.get_settings()
    await _safe_edit(callback.message, await _render_antibypass_text(settings), reply_markup=admin_antibypass_menu(settings))
    await callback.answer()


@Client.on_callback_query(filters.regex(r"^admin_ab_toggle$"))
async def admin_ab_toggle_cb(client: Client, callback: CallbackQuery):
    if not is_admin(callback.from_user.id):
        return await callback.answer("⛔️ Unauthorized.", show_alert=True)
    settings = await database.get_settings()
    new_val = not settings.get("anti_bypass_enabled", True)
    settings = await database.update_settings(anti_bypass_enabled=new_val)
    await _safe_edit(callback.message, await _render_antibypass_text(settings), reply_markup=admin_antibypass_menu(settings))
    await callback.answer(f"Anti-Bypass {'Enabled' if new_val else 'Disabled'}")


@Client.on_callback_query(filters.regex(r"^admin_ab_time:(\d+)$"))
async def admin_ab_time_cb(client: Client, callback: CallbackQuery):
    if not is_admin(callback.from_user.id):
        return await callback.answer("⛔️ Unauthorized.", show_alert=True)
    seconds = int(callback.matches[0].group(1))
    settings = await database.update_settings(min_verify_seconds=seconds)
    await _safe_edit(callback.message, await _render_antibypass_text(settings), reply_markup=admin_antibypass_menu(settings))
    await callback.answer(f"Min verification time set to {seconds}s")


@Client.on_callback_query(filters.regex(r"^admin_ab_time_custom$"))
async def admin_ab_time_custom_cb(client: Client, callback: CallbackQuery):
    if not is_admin(callback.from_user.id):
        return await callback.answer("⛔️ Unauthorized.", show_alert=True)
    ADMIN_STATES[callback.from_user.id] = "ab_time_custom"
    await _safe_edit(
        callback.message,
        "✏️ **Set Custom Min Verification Time**\n\n"
        "Send the minimum seconds required to pass verification (e.g. `20s`, `30s`, `1m`, or `25`):",
        reply_markup=admin_cancel_menu("admin_antibypass"),
    )
    await callback.answer()


@Client.on_callback_query(filters.regex(r"^admin_ab_strikes:(\d+)$"))
async def admin_ab_strikes_cb(client: Client, callback: CallbackQuery):
    if not is_admin(callback.from_user.id):
        return await callback.answer("⛔️ Unauthorized.", show_alert=True)
    strikes = int(callback.matches[0].group(1))
    settings = await database.update_settings(max_bypass_strikes=strikes)
    await _safe_edit(callback.message, await _render_antibypass_text(settings), reply_markup=admin_antibypass_menu(settings))
    await callback.answer(f"Auto-ban threshold set to {strikes} strikes")


@Client.on_callback_query(filters.regex(r"^admin_ab_strikes_custom$"))
async def admin_ab_strikes_custom_cb(client: Client, callback: CallbackQuery):
    if not is_admin(callback.from_user.id):
        return await callback.answer("⛔️ Unauthorized.", show_alert=True)
    ADMIN_STATES[callback.from_user.id] = "ab_strikes_custom"
    await _safe_edit(
        callback.message,
        "✏️ **Set Custom Auto-Ban Strikes**\n\n"
        "Send how many bypass attempts before instant ban (e.g. `5`):",
        reply_markup=admin_cancel_menu("admin_antibypass"),
    )
    await callback.answer()


@Client.on_callback_query(filters.regex(r"^admin_ban_user$"))
async def admin_ban_user_cb(client: Client, callback: CallbackQuery):
    if not is_admin(callback.from_user.id):
        return await callback.answer("⛔️ Unauthorized.", show_alert=True)
    ADMIN_STATES[callback.from_user.id] = "ban_user"
    await _safe_edit(
        callback.message,
        "🚫 **Ban User**\n\nSend `<user_id>` or `<user_id> <reason>`:",
        reply_markup=admin_cancel_menu("admin_antibypass"),
    )
    await callback.answer()


@Client.on_callback_query(filters.regex(r"^admin_unban_user$"))
async def admin_unban_user_cb(client: Client, callback: CallbackQuery):
    if not is_admin(callback.from_user.id):
        return await callback.answer("⛔️ Unauthorized.", show_alert=True)
    ADMIN_STATES[callback.from_user.id] = "unban_user"
    await _safe_edit(
        callback.message,
        "✅ **Unban User**\n\nSend the `<user_id>` to unban (also resets their bypass strikes):",
        reply_markup=admin_cancel_menu("admin_antibypass"),
    )
    await callback.answer()


# ---------------- Interactive State Input Handler ---------------- #

@Client.on_message(
    filters.private
    & ~filters.command(["start", "help", "terms", "verify", "admin", "addpremium", "removepremium", "broadcast", "ban", "unban"]),
    group=-1,
)
async def handle_admin_state_input(client: Client, message: Message):
    if not message.from_user or not is_admin(message.from_user.id):
        return
    user_id = message.from_user.id
    state = ADMIN_STATES.get(user_id)
    if not state:
        return

    await _process_admin_state(client, message, user_id, state)
    # Stop propagation AFTER processing so group=0 handlers (e.g. handle_zip) don't run
    message.stop_propagation()


async def _process_admin_state(client: Client, message: Message, user_id: int, state: str):
    text = (message.text or "").strip()
    raw_input = (message.text or message.caption or "").strip()
    if raw_input.lower() == "/cancel":
        ADMIN_STATES.pop(user_id, None)
        return await message.reply("❌ Action cancelled.", reply_markup=admin_menu())

    if state == "broadcast":
        ADMIN_STATES.pop(user_id, None)
        status = await message.reply("📢 Broadcasting message...")
        return await _run_broadcast(client, status, source_message=message)

    if state == "free_limit_custom":
        try:
            limit = int(text)
            if limit < -1:
                raise ValueError
        except ValueError:
            return await message.reply(
                "❌ Please enter a valid integer (`-1` for Unlimited, `0` to disable, or `1+`).",
                reply_markup=admin_cancel_menu("admin_free_limit"),
            )
        ADMIN_STATES.pop(user_id, None)
        settings = await database.update_settings(free_daily_limit=limit)
        return await message.reply(await _render_free_limit_text(settings), reply_markup=admin_free_limit_menu(settings))

    if state == "free_maxsize_custom":
        try:
            size_mb = int(text)
            if not (1 <= size_mb <= 2000):
                raise ValueError
        except ValueError:
            return await message.reply(
                "❌ Please enter a valid number between `1` and `2000` MB.",
                reply_markup=admin_cancel_menu("admin_free_maxsize"),
            )
        ADMIN_STATES.pop(user_id, None)
        settings = await database.update_settings(free_max_file_size_mb=size_mb)
        return await message.reply(
            f"✅ Free Max File Size updated to **{size_mb} MB**.",
            reply_markup=admin_free_maxsize_menu(settings),
        )

    if state == "fsub_channel":
        channel_input = None
        if message.forward_from_chat:
            channel_input = message.forward_from_chat.id
        elif text:
            channel_input = text
        if not channel_input:
            return await message.reply(
                "❌ Please send a channel `@username`, `-100...` ID, or forward a message from the channel.",
                reply_markup=admin_cancel_menu("admin_fsub"),
            )
        ok, info_msg, normalized, invite_link = await verify_channel_setup(client, channel_input)
        if not ok:
            return await message.reply(info_msg, reply_markup=admin_cancel_menu("admin_fsub"))
        ADMIN_STATES.pop(user_id, None)
        settings = await database.update_settings(
            force_sub_channel=normalized,
            force_sub_invite_link=invite_link,
            force_sub_enabled=True,
        )
        return await message.reply(
            f"{info_msg}\n\n" + await _render_fsub_text(settings),
            reply_markup=admin_fsub_menu(settings),
        )

    if state == "fsub_link":
        if not (text.startswith("https://t.me/") or text.startswith("http://t.me/")) or not _is_valid_http_url(text) or not urlparse(text).path.strip("/"):
            return await message.reply(
                "❌ Please send a valid Telegram link starting with `https://t.me/`.",
                reply_markup=admin_cancel_menu("admin_fsub"),
            )
        ADMIN_STATES.pop(user_id, None)
        settings = await database.update_settings(force_sub_invite_link=text)
        return await message.reply(await _render_fsub_text(settings), reply_markup=admin_fsub_menu(settings))

    if state == "user_ad_time_custom":
        seconds = parse_duration(text)
        if seconds is None or seconds < 10 or seconds > 169200:
            return await message.reply(
                "❌ Invalid duration. Send between `10s` and `47h` (Telegram 48h delete limit), e.g. `1m`, `5m`, `15m`, or `300`.",
                reply_markup=admin_cancel_menu("admin_user_ad_menu"),
            )
        ADMIN_STATES.pop(user_id, None)
        settings = await database.update_settings(user_auto_delete_time=seconds)
        delay = format_duration(seconds)
        return await message.reply(
            f"✅ User input ZIP auto-delete time set to **{delay}**.",
            reply_markup=admin_user_ad_menu(settings),
        )

    if state == "ad_time_custom":
        seconds = parse_duration(text)
        if seconds is None or seconds < 5 or seconds > 169200:
            return await message.reply(
                "❌ Invalid duration. Send between `5s` and `47h` (Telegram 48h delete limit), e.g. `5m`, `1h`, `12h`, or `43200`.",
                reply_markup=admin_cancel_menu("admin_result_ad_menu"),
            )
        ADMIN_STATES.pop(user_id, None)
        settings = await database.update_settings(auto_delete_time=seconds)
        delay = format_duration(seconds)
        return await message.reply(
            f"✅ Result files auto-delete time set to **{delay}**.",
            reply_markup=admin_result_ad_menu(settings),
        )

    if state == "cd_time_custom":
        seconds = parse_duration(text)
        if seconds is None or seconds < 0 or seconds > 315360000:
            return await message.reply(
                "❌ Invalid duration. Send `0` to disable, or e.g. `30s`, `2m`, `1h`.",
                reply_markup=admin_cancel_menu("admin_cooldown_menu"),
            )
        ADMIN_STATES.pop(user_id, None)
        settings = await database.update_settings(free_cooldown_seconds=seconds)
        return await message.reply(await _render_cooldown_text(settings), reply_markup=admin_cooldown_menu(settings))

    if state == "prem_days_custom":
        try:
            days = int(text)
            if not (1 <= days <= 36500):
                raise ValueError
        except ValueError:
            return await message.reply(
                "❌ Please enter a positive integer number of days between `1` and `36500` (e.g. `30`).",
                reply_markup=admin_cancel_menu("admin_time_limits"),
            )
        ADMIN_STATES.pop(user_id, None)
        settings = await database.update_settings(premium_default_days=days)
        return await message.reply(await _render_time_limits_text(settings), reply_markup=admin_time_limits_menu())

    if state == "prem_add":
        parts = text.split()
        try:
            target_id = int(parts[0])
            settings = await database.get_settings()
            days = int(parts[1]) if len(parts) > 1 else settings.get("premium_default_days", config.PREMIUM_DEFAULT_DAYS)
            if not (1 <= days <= 36500):
                raise ValueError
        except (ValueError, IndexError):
            return await message.reply(
                "❌ Invalid format. Send `<user_id>` or `<user_id> <days>` (e.g. `123456789 30`).",
                reply_markup=admin_cancel_menu("admin_premium"),
            )
        ADMIN_STATES.pop(user_id, None)
        await database.make_premium(target_id, days)
        return await message.reply(
            f"✅ User `{target_id}` has been granted premium for **{days} days**.",
            reply_markup=admin_premium_menu(),
        )

    if state == "prem_remove":
        try:
            target_id = int(text)
        except ValueError:
            return await message.reply(
                "❌ Invalid user ID. Send a numeric Telegram user ID.",
                reply_markup=admin_cancel_menu("admin_premium"),
            )
        ADMIN_STATES.pop(user_id, None)
        await database.remove_premium(target_id)
        return await message.reply(
            f"✅ Premium removed for user `{target_id}`.",
            reply_markup=admin_premium_menu(),
        )

    if state == "short_url":
        if not text or " " in text:
            return await message.reply(
                "❌ Please send a valid domain or URL without spaces (e.g. `shrinkme.io` or `https://gplinks.co`).",
                reply_markup=admin_cancel_menu("admin_shortener"),
            )
        ADMIN_STATES.pop(user_id, None)
        settings = await database.update_settings(shortener_url=text)
        return await message.reply(await _render_shortener_text(settings), reply_markup=admin_shortener_menu(settings))

    if state == "short_api":
        if not text or " " in text:
            return await message.reply(
                "❌ Please send a valid API key without spaces.",
                reply_markup=admin_cancel_menu("admin_shortener"),
            )
        ADMIN_STATES.pop(user_id, None)
        settings = await database.update_settings(shortener_api=text)
        return await message.reply(await _render_shortener_text(settings), reply_markup=admin_shortener_menu(settings))

    if state == "short_dur_custom":
        seconds = parse_duration(text)
        if seconds is None or seconds < 60 or seconds > 315360000:
            return await message.reply(
                "❌ Invalid duration. Send at least `1m` (e.g. `6h`, `12h`, `24h`, or `43200`).",
                reply_markup=admin_cancel_menu("admin_short_duration"),
            )
        ADMIN_STATES.pop(user_id, None)
        settings = await database.update_settings(verify_duration_seconds=seconds)
        dur = format_duration(seconds)
        return await message.reply(
            f"✅ Token access duration set to **{dur}**.",
            reply_markup=admin_short_duration_menu(settings),
        )

    if state == "short_tutorial":
        if not _is_valid_http_url(text):
            return await message.reply(
                "❌ Please send a valid URL starting with `https://` or `http://`.",
                reply_markup=admin_cancel_menu("admin_shortener"),
            )
        ADMIN_STATES.pop(user_id, None)
        settings = await database.update_settings(verify_tutorial_url=text)
        return await message.reply(await _render_shortener_text(settings), reply_markup=admin_shortener_menu(settings))

    if state == "ab_time_custom":
        seconds = parse_duration(text)
        if seconds is None or seconds < 5 or seconds > 600:
            return await message.reply(
                "❌ Invalid duration. Send between `5s` and `10m` (e.g. `20s`, `30s`, `1m`, or `25`).",
                reply_markup=admin_cancel_menu("admin_antibypass"),
            )
        ADMIN_STATES.pop(user_id, None)
        settings = await database.update_settings(min_verify_seconds=seconds)
        return await message.reply(await _render_antibypass_text(settings), reply_markup=admin_antibypass_menu(settings))

    if state == "ab_strikes_custom":
        try:
            strikes = int(text)
            if strikes < 1:
                raise ValueError
        except ValueError:
            return await message.reply(
                "❌ Please enter a positive whole number (e.g. `5`).",
                reply_markup=admin_cancel_menu("admin_antibypass"),
            )
        ADMIN_STATES.pop(user_id, None)
        settings = await database.update_settings(max_bypass_strikes=strikes)
        return await message.reply(await _render_antibypass_text(settings), reply_markup=admin_antibypass_menu(settings))

    if state == "ban_user":
        parts = text.split(None, 1)
        try:
            target_id = int(parts[0])
        except (ValueError, IndexError):
            return await message.reply(
                "❌ Invalid format. Send `<user_id>` or `<user_id> <reason>`.",
                reply_markup=admin_cancel_menu("admin_antibypass"),
            )
        if is_admin(target_id):
            return await message.reply(
                "❌ Cannot ban an administrator.",
                reply_markup=admin_cancel_menu("admin_antibypass"),
            )
        reason = parts[1] if len(parts) > 1 else "Banned by administrator"
        ADMIN_STATES.pop(user_id, None)
        await database.ban_user(target_id, reason)
        settings = await database.get_settings()
        return await message.reply(
            f"🚫 User {target_id} banned.\nReason: {reason}",
            reply_markup=admin_antibypass_menu(settings),
            parse_mode=ParseMode.DISABLED,
        )

    if state == "unban_user":
        try:
            target_id = int(text)
        except ValueError:
            return await message.reply(
                "❌ Invalid user ID. Send a numeric Telegram user ID.",
                reply_markup=admin_cancel_menu("admin_antibypass"),
            )
        ADMIN_STATES.pop(user_id, None)
        await database.unban_user(target_id)
        settings = await database.get_settings()
        return await message.reply(
            f"✅ User `{target_id}` unbanned (strikes reset).\n\n" + await _render_antibypass_text(settings),
            reply_markup=admin_antibypass_menu(settings),
        )
