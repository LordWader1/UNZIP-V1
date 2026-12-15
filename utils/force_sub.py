import logging
from pyrogram import Client
from pyrogram.enums import ChatMemberStatus
from pyrogram.errors import (
    ChannelPrivate,
    ChatAdminRequired,
    PeerIdInvalid,
    UserNotParticipant,
    UsernameInvalid,
    UsernameNotOccupied,
)
import config
import database
from keyboards.menus import force_sub_keyboard

logger = logging.getLogger(__name__)


def parse_channel_identifier(raw: str | int) -> str | int:
    if isinstance(raw, int):
        return raw
    text = raw.strip()
    if text.startswith("https://t.me/") or text.startswith("http://t.me/") or text.startswith("t.me/"):
        slug = text.split("t.me/", 1)[1].split("?", 1)[0].strip("/")
        if slug.startswith("c/"):
            parts = slug.split("/")
            if len(parts) >= 2 and parts[1].isdigit():
                return int(f"-100{parts[1]}")
        elif slug and not slug.startswith("+") and not slug.startswith("joinchat/"):
            return f"@{slug.split('/')[0]}"
    if text.lstrip("-").isdigit():
        return int(text)
    if not text.startswith("@"):
        return f"@{text}"
    return text


async def resolve_invite_link(client: Client, channel: str | int, existing_link: str | None = None) -> str | None:
    if existing_link:
        return existing_link
    try:
        chat = await client.get_chat(channel)
        if chat.username:
            return f"https://t.me/{chat.username}"
        if chat.invite_link:
            return chat.invite_link
        return await client.export_chat_invite_link(chat.id)
    except Exception as e:
        logger.warning("Could not resolve invite link for %s: %s", channel, e)
        if isinstance(channel, str) and channel.startswith("@"):
            return f"https://t.me/{channel.lstrip('@')}"
        return None


async def verify_channel_setup(client: Client, channel_input: str | int) -> tuple[bool, str, str | int | None, str | None]:
    """Validate that the bot can access the channel and check membership."""
    channel = parse_channel_identifier(channel_input)
    try:
        chat = await client.get_chat(channel)
    except Exception as e:
        return False, f"❌ Could not access channel `{channel}`:\n`{e}`", None, None

    try:
        me_id = client.me.id if getattr(client, "me", None) else "me"
        bot_member = await client.get_chat_member(chat.id, me_id)
        if bot_member.status not in (ChatMemberStatus.ADMINISTRATOR, ChatMemberStatus.OWNER):
            return (
                False,
                f"⚠️ I found **{chat.title}**, but I am not an **Administrator** there.\n"
                "Please promote me to Admin in that channel/group so I can verify subscribers, then try again.",
                None,
                None,
            )
    except Exception as e:
        return (
            False,
            f"⚠️ Could not verify my admin permissions in **{chat.title}**:\n`{e}`\n\n"
            "Make sure I am added as an Administrator in the channel.",
            None,
            None,
        )

    invite_link = await resolve_invite_link(client, chat.id)
    normalized = f"@{chat.username}" if chat.username else chat.id
    return True, f"✅ Channel **{chat.title}** (`{normalized}`) verified!", normalized, invite_link


async def check_force_sub(client: Client, user_id: int) -> tuple[bool, str | None]:
    """Return (is_allowed, invite_link_if_blocked)."""
    if user_id in config.ADMIN_IDS:
        return True, None

    settings = await database.get_settings()
    if not settings.get("force_sub_enabled"):
        return True, None

    channel = settings.get("force_sub_channel")
    if not channel:
        return True, None

    channel = parse_channel_identifier(channel)
    invite_link = settings.get("force_sub_invite_link")

    try:
        member = await client.get_chat_member(channel, user_id)
        if member.status in (ChatMemberStatus.LEFT, ChatMemberStatus.BANNED):
            invite_link = await resolve_invite_link(client, channel, invite_link)
            if invite_link and invite_link != settings.get("force_sub_invite_link"):
                await database.update_settings(force_sub_invite_link=invite_link)
            return False, invite_link
        return True, None
    except UserNotParticipant:
        invite_link = await resolve_invite_link(client, channel, invite_link)
        if invite_link and invite_link != settings.get("force_sub_invite_link"):
            await database.update_settings(force_sub_invite_link=invite_link)
        return False, invite_link
    except (ChatAdminRequired, ChannelPrivate, UsernameInvalid, UsernameNotOccupied, PeerIdInvalid) as e:
        logger.error("Force Subscribe check failed for channel %s: %s", channel, e)
        return True, None
    except Exception as e:
        logger.error("Unexpected Force Subscribe error: %s", e)
        return True, None


async def send_force_sub_prompt(message, invite_link: str | None):
    text = (
        "📢 **Subscription Required!**\n\n"
        "You must join our official channel before using this bot.\n"
        "Please join using the button below, then tap **✅ I Joined / Try Again**."
    )
    if invite_link:
        await message.reply(text, reply_markup=force_sub_keyboard(invite_link))
    else:
        await message.reply(
            "📢 **Subscription Required!**\n\n"
            "Please join our channel to use this bot (contact admin if the invite link is missing)."
        )
