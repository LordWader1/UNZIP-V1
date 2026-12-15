import asyncio
import logging
import os

try:
    asyncio.get_event_loop()
except RuntimeError:
    asyncio.set_event_loop(asyncio.new_event_loop())

from pyrogram import Client, idle
import config
from utils.auto_delete import recover_pending_deletes

logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(levelname)s - %(message)s")

# Ensure temp directories exist
os.makedirs("downloads", exist_ok=True)
os.makedirs("temp", exist_ok=True)


async def main():
    app = Client(
        "ZIPExtractorBot",
        api_id=config.API_ID,
        api_hash=config.API_HASH,
        bot_token=config.BOT_TOKEN,
        plugins=dict(root="handlers"),
    )
    logging.info("Bot is starting...")
    await app.start()
    await recover_pending_deletes(app)
    logging.info("Bot is running.")
    try:
        await idle()
    finally:
        await app.stop()


if __name__ == "__main__":
    loop = asyncio.get_event_loop()
    loop.run_until_complete(main())
