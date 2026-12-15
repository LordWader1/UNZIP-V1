import time
import math
from utils.helpers import format_bytes

async def progress_for_pyrogram(current, total, ud_type, message, start):
    if total <= 0:
        return
    now = time.time()
    diff = max(now - start, 0.001)
    if round(diff % 10.00) == 0 or current == total:
        percentage = current * 100 / total
        speed = max(current / diff, 1)
        elapsed_time = round(diff) * 1000
        time_to_completion = round((total - current) / speed) * 1000
        estimated_total_time = elapsed_time + time_to_completion

        progress = "[{0}{1}] \n".format(
            ''.join(["█" for i in range(math.floor(percentage / 5))]),
            ''.join(["░" for i in range(20 - math.floor(percentage / 5))])
        )

        tmp = progress + "{0} of {1}\nSpeed: {2}/s\nETA: {3}\n".format(
            format_bytes(current), format_bytes(total),
            format_bytes(speed),
            time.strftime('%H:%M:%S', time.gmtime(time_to_completion / 1000))
        )
        
        try:
            await message.edit(text=f"**{ud_type}**\n\n{tmp}")
        except Exception:
            pass