import asyncio
import os
from pyrogram import Client
from pyrogram.enums import ParseMode
from pyrogram.errors import FloodWait
from pyrogram.types import Message

SUPPORTED_MEDIA = {
    "video": [".mp4", ".mkv", ".avi", ".mov", ".webm"],
    "audio": [".mp3", ".m4a", ".aac", ".wav", ".flac", ".ogg"],
    "image": [".jpg", ".jpeg", ".png", ".webp", ".gif"],
    "document": [".pdf", ".epub", ".txt"],
}


def get_file_type(ext: str):
    ext = ext.lower()
    for f_type, extensions in SUPPORTED_MEDIA.items():
        if ext in extensions:
            return f_type
    return None


async def _send_media(app: Client, chat_id: int, f_type: str, file_path: str, caption: str) -> Message:
    ext = os.path.splitext(file_path)[1].lower()
    safe_caption = caption[:1024]
    if f_type == "video":
        return await app.send_video(chat_id, video=file_path, caption=safe_caption, parse_mode=ParseMode.DISABLED)
    if f_type == "audio":
        return await app.send_audio(chat_id, audio=file_path, caption=safe_caption, parse_mode=ParseMode.DISABLED)
    if f_type == "image":
        if ext == ".gif":
            return await app.send_animation(chat_id, animation=file_path, caption=safe_caption, parse_mode=ParseMode.DISABLED)
        if ext == ".webp":
            return await app.send_document(chat_id, document=file_path, caption=safe_caption, parse_mode=ParseMode.DISABLED)
        return await app.send_photo(chat_id, photo=file_path, caption=safe_caption, parse_mode=ParseMode.DISABLED)
    return await app.send_document(chat_id, document=file_path, caption=safe_caption, parse_mode=ParseMode.DISABLED)


async def scan_and_upload(app: Client, message: Message, directory: str) -> tuple[int, int, list[int]]:
    uploaded = 0
    total_found = 0
    sent_message_ids: list[int] = []

    for root, _, files in os.walk(directory):
        for file in sorted(files):
            ext = os.path.splitext(file)[1]
            f_type = get_file_type(ext)
            if not f_type:
                continue

            file_path = os.path.join(root, file)
            if os.path.islink(file_path):
                continue

            total_found += 1
            if os.path.getsize(file_path) == 0:
                await app.send_message(
                    message.chat.id,
                    f"⚠️ Skipped empty file (0 bytes): {file}",
                    parse_mode=ParseMode.DISABLED,
                )
                continue

            status_msg = None
            try:
                status_msg = await app.send_message(
                    message.chat.id,
                    f"Uploading: {file}...",
                    parse_mode=ParseMode.DISABLED,
                )
                try:
                    sent = await _send_media(app, message.chat.id, f_type, file_path, file)
                except FloodWait as e:
                    await asyncio.sleep(e.value)
                    sent = await _send_media(app, message.chat.id, f_type, file_path, file)

                if sent and sent.id:
                    sent_message_ids.append(sent.id)

                await status_msg.delete()
                uploaded += 1
            except Exception as e:
                if status_msg:
                    try:
                        await status_msg.delete()
                    except Exception:
                        pass
                await app.send_message(
                    message.chat.id,
                    f"❌ Failed to upload {file}: {str(e)[:3000]}",
                    parse_mode=ParseMode.DISABLED,
                )

    return total_found, uploaded, sent_message_ids
