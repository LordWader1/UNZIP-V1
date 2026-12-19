import asyncio
import os
import re
import time
import uuid
from pyrogram import Client, filters
from pyrogram.enums import ParseMode
from pyrogram.errors import MessageNotModified
from pyrogram.types import CallbackQuery, Message
import config
import database
from keyboards.menus import premium_contact_keyboard, split_queue_keyboard
from services.media_uploader import scan_and_upload
from services.zip_extractor import extract_split_archive, extract_zip
from utils.auto_delete import schedule_auto_delete
from utils.force_sub import check_force_sub, send_force_sub_prompt
from utils.helpers import clean_up, format_bytes, format_duration
from utils.progress import progress_for_pyrogram
from utils.shortener import needs_verification, send_verification_prompt
from utils.terms import send_terms_prompt

# Per-user split archive queues and locks
SPLIT_SESSIONS: dict[int, dict] = {}
USER_LOCKS: dict[int, asyncio.Lock] = {}


def _get_user_lock(user_id: int) -> asyncio.Lock:
    lock = USER_LOCKS.get(user_id)
    if lock is None:
        lock = asyncio.Lock()
        USER_LOCKS[user_id] = lock
    return lock


def classify_archive_file(file_name: str, existing_session: dict | None = None) -> tuple[str | None, str | None, int]:
    """Return (kind, base_name, part_num) for supported single/split ZIP files."""
    name = file_name.strip()

    # e.g. archive.zip.001, archive.zip.002
    m = re.fullmatch(r"(.+?\.zip)\.(\d{2,})", name, re.IGNORECASE)
    if m:
        return "numeric_split", m.group(1), int(m.group(2))

    # e.g. archive.001, archive.002
    m = re.fullmatch(r"(.+?)\.(\d{3,})", name, re.IGNORECASE)
    if m:
        return "numeric_split", f"{m.group(1)}.zip", int(m.group(2))

    # e.g. archive.z01, archive.z02
    m = re.fullmatch(r"(.+?)\.z(\d{2,})", name, re.IGNORECASE)
    if m:
        return "z_split", m.group(1), int(m.group(2))

    if name.lower().endswith(".zip"):
        zip_base = name[:-4]
        if existing_session and existing_session.get("kind") == "z_split":
            if existing_session.get("base_name", "").lower() == zip_base.lower():
                return "z_split_final", existing_session["base_name"], 999999
        return "single_zip", name, 0

    return None, None, 0


async def _check_file_size(target: Message, user_id: int, file_size: int) -> bool:
    """Return True if within limit; otherwise reply with an error and return False."""
    user = await database.get_user(user_id)
    settings = await database.get_settings()
    is_premium = user.get("is_premium", False)
    max_mb = config.MAX_FILE_SIZE_MB if is_premium else settings.get("free_max_file_size_mb", config.MAX_FILE_SIZE_MB)
    if max_mb > 0 and file_size and file_size > max_mb * 1024 * 1024:
        if is_premium:
            await target.reply(f"🚫 File too large! Your maximum allowed size is **{max_mb} MB**.")
        else:
            await target.reply(
                f"🚫 File too large! Your maximum allowed size is **{max_mb} MB**.\n"
                f"Contact {config.OWNER_USERNAME} to upgrade to Premium for higher limits.",
                reply_markup=premium_contact_keyboard(),
            )
        return False
    return True


async def _consume_access_quota(target: Message, user_id: int) -> bool:
    """Check quota/cooldown and notify user if blocked."""
    allowed, reason, info = await database.check_user_access(user_id)
    if allowed:
        return True

    if reason == "premium_limit":
        await target.reply(f"🚫 You have reached your premium daily limit of {info['limit']} ZIPs.")
    elif reason == "free_disabled":
        await target.reply(
            f"🚫 Free tier extractions are currently disabled by the admin.\n"
            f"Contact {config.OWNER_USERNAME} to upgrade to Premium.",
            reply_markup=premium_contact_keyboard(),
        )
    elif reason == "cooldown":
        await target.reply(
            f"⏳ Please wait **{format_duration(info['remaining'])}** before sending another archive."
        )
    else:
        await target.reply(
            f"🚫 You have reached your Free Tier daily limit of **{info['limit']}** ZIP(s).\n"
            f"Contact {config.OWNER_USERNAME} to upgrade to Premium for unlimited access.",
            reply_markup=premium_contact_keyboard(),
        )
    return False


async def _finalize_upload(
    client: Client,
    chat_id: int,
    status_msg: Message,
    total_found: int,
    uploaded: int,
    sent_message_ids: list[int],
):
    if total_found == 0:
        await status_msg.edit("⚠️ Extraction complete, but no supported media files were found inside.")
        return

    latest_settings = await database.get_settings()
    ad_enabled = latest_settings.get("auto_delete_enabled", True)
    ad_delay = latest_settings.get("auto_delete_time", 43200)
    user_ad_enabled = latest_settings.get("user_auto_delete_enabled", True)
    user_ad_delay = latest_settings.get("user_auto_delete_time", 300)

    summary = f"✅ **Process Completed!**\nFound: {total_found}\nSuccessfully Uploaded: {uploaded}"
    notes = []
    if user_ad_enabled and user_ad_delay > 0:
        notes.append(f"🗑 Your uploaded file(s) are scheduled for removal in **{format_duration(user_ad_delay)}**.")
    if sent_message_ids and ad_enabled and ad_delay > 0:
        notes.append(f"⏳ Extracted files will be auto-deleted in **{format_duration(ad_delay)}**.")

    if notes:
        summary += "\n\n" + "\n".join(notes)

    await status_msg.edit(summary)
    if sent_message_ids and ad_enabled and ad_delay > 0:
        await schedule_auto_delete(
            client=client,
            chat_id=chat_id,
            message_ids=sent_message_ids,
            delay_seconds=ad_delay,
            status_message_id=status_msg.id,
        )


async def _handle_auto_delete_on_error(client: Client, chat_id: int, sent_message_ids: list[int]):
    if not sent_message_ids:
        return
    latest_settings = await database.get_settings()
    if latest_settings.get("auto_delete_enabled") and latest_settings.get("auto_delete_time", 0) > 0:
        await schedule_auto_delete(
            client=client,
            chat_id=chat_id,
            message_ids=sent_message_ids,
            delay_seconds=latest_settings["auto_delete_time"],
        )


def _safe_code(text: str) -> str:
    return text.replace("`", "'")


async def _safe_answer(callback: CallbackQuery, text: str | None = None, show_alert: bool = False):
    try:
        await callback.answer(text, show_alert=show_alert)
    except Exception:
        pass


def _format_split_queue_text(session: dict) -> str:
    parts = session["parts"]
    sorted_nums = sorted(parts.keys())
    total_size = sum(parts[n]["file_size"] for n in sorted_nums)
    lines = [
        "📦 **Split Archive Queue**",
        f"**Archive:** `{_safe_code(session['base_name'])}`",
        f"**Parts Received ({len(sorted_nums)}):**",
    ]
    for num in sorted_nums[:15]:
        p = parts[num]
        lines.append(f"• `{_safe_code(p['file_name'])}` ({format_bytes(p['file_size'])})")
    if len(sorted_nums) > 15:
        lines.append(f"• ...and {len(sorted_nums) - 15} more")

    lines.append(f"**Total Size:** {format_bytes(total_size)}")
    lines.append("\nSend any remaining parts, then tap **🗜 Extract Split Archive**.")
    return "\n".join(lines)


def _validate_split_sequence(session: dict) -> str | None:
    kind = session["kind"]
    parts = session["parts"]
    nums = sorted(parts.keys())
    if not nums:
        return "No split parts found in queue."

    if kind == "numeric_split":
        if len(nums) < 2:
            return "⚠️ Send at least 2 split parts (e.g. `.001` and `.002`) before extracting."
        start_idx = 0 if 0 in parts else 1
        missing = [i for i in range(start_idx, nums[-1] + 1) if i not in parts]
        if missing:
            missing_str = ", ".join(f".{m:03d}" for m in missing)
            return f"⚠️ Missing split part(s): `{missing_str}`"
        return None

    if kind == "z_split":
        if 999999 not in parts:
            return f"⚠️ Missing final `{session['base_name']}.zip` volume! Please send it before extracting."
        vol_nums = [n for n in nums if n != 999999]
        if not vol_nums:
            return "⚠️ No `.z01` split volumes found."
        missing = [i for i in range(1, vol_nums[-1] + 1) if i not in parts]
        if missing:
            missing_str = ", ".join(f".z{m:02d}" for m in missing)
            return f"⚠️ Missing split volume(s): `{missing_str}`"
        return None

    return "Unsupported split archive type."


@Client.on_message(filters.document & filters.private)
async def handle_zip(client: Client, message: Message):
    if not message.from_user:
        return
    file_name = message.document.file_name or ""
    user_id = message.from_user.id

    # 0. Ban Check
    banned, _ = await database.is_user_banned(user_id)
    if banned:
        return await message.reply(
            "🚫 **Access Blocked**\n\n"
            "You are banned from using this bot.\n"
            f"Contact {config.OWNER_USERNAME} if you believe this is a mistake."
        )

    # 1. Force Subscribe Check
    ok, invite_link = await check_force_sub(client, user_id)
    if not ok:
        return await send_force_sub_prompt(message, invite_link)

    # 1b. Terms of Use Acceptance Check
    if not await database.has_accepted_terms(user_id):
        return await send_terms_prompt(message)

    # 2. Shortener Verification Check (12h Access Token)
    must_verify, verify_settings = await needs_verification(user_id)
    if must_verify:
        return await send_verification_prompt(client, message, verify_settings)

    lock = _get_user_lock(user_id)
    async with lock:
        existing_session = SPLIT_SESSIONS.get(user_id)
        kind, base_name, part_num = classify_archive_file(file_name, existing_session)

        if kind is None:
            return await message.reply(
                "❌ Please send a valid `.zip` file or split archive parts "
                "(e.g. `file.zip.001`, `file.zip.002`, or `file.z01` + `file.zip`)."
            )

        # 3. Check File Size Limit before queuing or consuming quota
        if not await _check_file_size(message, user_id, message.document.file_size or 0):
            return

        # 4. Handle Split Archive Part Queuing
        if kind in ("numeric_split", "z_split", "z_split_final"):
            session_kind = "z_split" if kind == "z_split_final" else kind
            if existing_session and (
                existing_session["base_name"].lower() != base_name.lower()
                or existing_session["kind"] != session_kind
            ):
                return await message.reply(
                    f"⚠️ You already have pending parts for `{existing_session['base_name']}`.\n"
                    "Please extract or clear that queue first before starting a new split archive.",
                    reply_markup=split_queue_keyboard(),
                )

            if not existing_session:
                existing_session = {
                    "kind": session_kind,
                    "base_name": base_name,
                    "chat_id": message.chat.id,
                    "parts": {},
                    "status_msg_id": None,
                }
                SPLIT_SESSIONS[user_id] = existing_session

            existing_session["parts"][part_num] = {
                "msg_id": message.id,
                "file_name": file_name,
                "file_size": message.document.file_size or 0,
            }

            old_msg_id = existing_session.get("status_msg_id")
            if old_msg_id:
                try:
                    await client.delete_messages(message.chat.id, old_msg_id)
                except Exception:
                    pass

            status = await message.reply(
                _format_split_queue_text(existing_session),
                reply_markup=split_queue_keyboard(),
            )
            existing_session["status_msg_id"] = status.id
            return

    # 5. Single .zip extraction flow
    if not await _consume_access_quota(message, user_id):
        return

    status_msg = await message.reply("⏳ Downloading your ZIP file...")

    job_id = str(uuid.uuid4())
    zip_path = os.path.join("downloads", f"{job_id}.zip")
    extract_path = os.path.join("temp", job_id)
    sent_message_ids: list[int] = []

    try:
        start_time = time.time()
        downloaded = await client.download_media(
            message,
            file_name=zip_path,
            progress=progress_for_pyrogram,
            progress_args=("⬇️ Downloading...", status_msg, start_time),
        )
        if not downloaded or not os.path.exists(zip_path):
            raise RuntimeError("Failed to download the ZIP file from Telegram.")

        # Schedule auto-delete for user's input ZIP message after download finishes
        dl_settings = await database.get_settings()
        if dl_settings.get("user_auto_delete_enabled", True) and dl_settings.get("user_auto_delete_time", 300) > 0:
            await schedule_auto_delete(
                client=client,
                chat_id=message.chat.id,
                message_ids=[message.id],
                delay_seconds=dl_settings["user_auto_delete_time"],
            )

        await status_msg.edit("🗜 Extracting archive. This may take a moment...")
        await extract_zip(zip_path, extract_path)
        clean_up(zip_path)

        await status_msg.edit("📤 Scanning and uploading media files...")
        total_found, uploaded, sent_message_ids = await scan_and_upload(client, message, extract_path)
        await _finalize_upload(client, message.chat.id, status_msg, total_found, uploaded, sent_message_ids)

    except Exception as e:
        try:
            await status_msg.edit(
                f"❌ An error occurred during processing:\n{str(e)[:3500]}",
                parse_mode=ParseMode.DISABLED,
            )
        except Exception:
            pass
        await _handle_auto_delete_on_error(client, message.chat.id, sent_message_ids)
    finally:
        clean_up(zip_path)
        clean_up(extract_path)


@Client.on_callback_query(filters.regex(r"^split_clear$"))
async def split_clear_callback(client: Client, callback: CallbackQuery):
    user_id = callback.from_user.id
    banned, _ = await database.is_user_banned(user_id)
    if banned:
        return await callback.answer("🚫 You are banned from using this bot.", show_alert=True)
    SPLIT_SESSIONS.pop(user_id, None)
    try:
        await callback.message.edit_text("🗑 Split archive queue cleared.")
    except MessageNotModified:
        pass
    await callback.answer("Cleared.")


@Client.on_callback_query(filters.regex(r"^split_extract$"))
async def split_extract_callback(client: Client, callback: CallbackQuery):
    user_id = callback.from_user.id
    banned, _ = await database.is_user_banned(user_id)
    if banned:
        return await callback.answer("🚫 You are banned from using this bot.", show_alert=True)
    lock = _get_user_lock(user_id)

    async with lock:
        session = SPLIT_SESSIONS.get(user_id)
        if not session:
            return await callback.answer("❌ No split archive queue found. Send your split parts first.", show_alert=True)

        ok, invite_link = await check_force_sub(client, user_id)
        if not ok:
            await callback.answer("📢 Please join our channel first.", show_alert=True)
            return await send_force_sub_prompt(callback.message, invite_link)

        if not await database.has_accepted_terms(user_id):
            await callback.answer("📜 Please accept our Terms of Use first.", show_alert=True)
            return await send_terms_prompt(callback.message)

        must_verify, verify_settings = await needs_verification(user_id)
        if must_verify:
            await callback.answer("🔐 Verification required.", show_alert=True)
            return await send_verification_prompt(client, callback.message, verify_settings, user_id=user_id)

        err = _validate_split_sequence(session)
        if err:
            return await callback.answer(err, show_alert=True)

        total_bytes = sum(p["file_size"] for p in session["parts"].values())
        if not await _check_file_size(callback.message, user_id, total_bytes):
            return await callback.answer("🚫 Combined file size exceeds your limit.", show_alert=True)

        if not await _consume_access_quota(callback.message, user_id):
            return await callback.answer("🚫 Limit or cooldown reached.", show_alert=True)

        SPLIT_SESSIONS.pop(user_id, None)

    await _safe_answer(callback, "Starting split archive extraction...")
    status_msg = callback.message
    parts = session["parts"]
    sorted_nums = sorted(parts.keys())

    job_id = str(uuid.uuid4())
    parts_dir = os.path.join("downloads", job_id)
    merged_zip_path = os.path.join(parts_dir, f"merged_{job_id}.zip")
    extract_path = os.path.join("temp", job_id)
    os.makedirs(parts_dir, exist_ok=True)
    sent_message_ids: list[int] = []

    try:
        msg_ids = [parts[n]["msg_id"] for n in sorted_nums]
        part_messages = []
        for i in range(0, len(msg_ids), 200):
            batch = await client.get_messages(session["chat_id"], msg_ids[i : i + 200])
            if isinstance(batch, list):
                part_messages.extend(batch)
            else:
                part_messages.append(batch)

        downloaded_paths: list[str] = []
        total_parts = len(sorted_nums)
        for idx, (num, part_msg) in enumerate(zip(sorted_nums, part_messages), start=1):
            p_info = parts[num]
            if not part_msg or not part_msg.document:
                raise ValueError(f"Could not access `{p_info['file_name']}` (message may have been deleted).")

            safe_part_name = os.path.basename(p_info["file_name"].replace("\\", "/"))
            if session["kind"] == "z_split":
                safe_base = os.path.basename(session["base_name"].replace("\\", "/"))
                if safe_base in ("", ".", ".."):
                    safe_base = "archive"
                _, ext = os.path.splitext(safe_part_name)
                safe_part_name = f"{safe_base}{ext.lower()}"
            dest_path = os.path.join(parts_dir, safe_part_name)
            await status_msg.edit(
                f"⬇️ Downloading part {idx}/{total_parts}: {safe_part_name}...",
                parse_mode=ParseMode.DISABLED,
            )
            start_time = time.time()
            downloaded = await client.download_media(
                part_msg,
                file_name=dest_path,
                progress=progress_for_pyrogram,
                progress_args=(f"⬇️ Downloading part {idx}/{total_parts}...", status_msg, start_time),
            )
            if not downloaded or not os.path.exists(dest_path):
                raise RuntimeError(f"Failed to download split part {safe_part_name} from Telegram.")
            downloaded_paths.append(dest_path)

        # Schedule auto-delete for user's uploaded split part messages after download finishes
        dl_settings = await database.get_settings()
        if dl_settings.get("user_auto_delete_enabled", True) and dl_settings.get("user_auto_delete_time", 300) > 0:
            await schedule_auto_delete(
                client=client,
                chat_id=session["chat_id"],
                message_ids=msg_ids,
                delay_seconds=dl_settings["user_auto_delete_time"],
            )

        await status_msg.edit("🧩 Merging and extracting split archive. This may take a moment...")
        await extract_split_archive(session["kind"], downloaded_paths, extract_path, merged_zip_path)
        clean_up(parts_dir)

        await status_msg.edit("📤 Scanning and uploading media files...")
        total_found, uploaded, sent_message_ids = await scan_and_upload(client, status_msg, extract_path)
        await _finalize_upload(client, session["chat_id"], status_msg, total_found, uploaded, sent_message_ids)

    except Exception as e:
        try:
            await status_msg.edit(
                f"❌ An error occurred during split extraction:\n{str(e)[:3500]}",
                parse_mode=ParseMode.DISABLED,
            )
        except Exception:
            pass
        await _handle_auto_delete_on_error(client, session["chat_id"], sent_message_ids)
    finally:
        clean_up(parts_dir)
        clean_up(extract_path)
