import asyncio
import json
import os
import time

from pyrogram import Client, filters, idle
from pyrogram.enums import ChatMembersFilter, ChatType
from pyrogram.errors import FloodWait
from pyrogram.types import InlineKeyboardButton, InlineKeyboardMarkup

API_ID = int(os.getenv("API_ID", "0"))
API_HASH = os.getenv("API_HASH", "")
BOT_TOKEN = os.getenv("BOT_TOKEN", "")
SESSION_STRING = os.getenv("SESSION_STRING", "")
OWNER_ID = int(os.getenv("OWNER_ID", "0"))
WORKERS = int(os.getenv("WORKERS", "6"))

STATE_FILE = "state.json"
running = set()


def save_state(chat_id):
    try:
        with open(STATE_FILE, "w") as f:
            json.dump({"chat_id": chat_id}, f)
    except Exception:
        pass


def load_state():
    try:
        with open(STATE_FILE, "r") as f:
            return json.load(f).get("chat_id")
    except Exception:
        return None


def clear_state():
    try:
        if os.path.exists(STATE_FILE):
            os.remove(STATE_FILE)
    except Exception:
        pass


async def get_admin_ids(user, chat_id):
    ids = set()
    async for m in user.get_chat_members(chat_id, filter=ChatMembersFilter.ADMINISTRATORS):
        ids.add(m.user.id)
    return ids


async def ban_one(user, chat_id, uid, stats):
    for _ in range(6):
        try:
            await user.ban_chat_member(chat_id, uid)
            stats["banned"] += 1
            return
        except FloodWait as e:
            await asyncio.sleep(e.value + 1)
        except Exception:
            stats["failed"] += 1
            return
    stats["failed"] += 1


async def worker(user, chat_id, queue, stats):
    while True:
        uid = await queue.get()
        try:
            await ban_one(user, chat_id, uid, stats)
        except Exception:
            pass
        finally:
            queue.task_done()


async def run_banall(user, chat_id, notify):
    save_state(chat_id)
    stats = {"banned": 0, "failed": 0}
    start = time.time()

    for _ in range(15):
        try:
            admin_ids = await get_admin_ids(user, chat_id)
        except Exception:
            admin_ids = set()
        me = await user.get_me()
        admin_ids.add(me.id)

        members = []
        async for m in user.get_chat_members(chat_id):
            if m.user.id not in admin_ids:
                members.append(m.user.id)

        if not members:
            break

        queue = asyncio.Queue()
        for uid in members:
            queue.put_nowait(uid)

        tasks = [
            asyncio.create_task(worker(user, chat_id, queue, stats))
            for _ in range(WORKERS)
        ]

        last_update = 0
        while not queue.empty() or any(not t.done() for t in tasks):
            await asyncio.sleep(2)
            if stats["banned"] - last_update >= 20:
                last_update = stats["banned"]
                await notify(f"Chal raha hai...\nBanned: {stats['banned']} | Failed: {stats['failed']}")
            if queue.empty():
                await queue.join()
                break

        for t in tasks:
            t.cancel()

    clear_state()
    taken = int(time.time() - start)
    await notify(f"Ho gaya.\nBanned: {stats['banned']}\nFailed: {stats['failed']}\nTime: {taken} sec")


async def main():
    user = Client("banall_user", api_id=API_ID, api_hash=API_HASH,
                   session_string=SESSION_STRING, in_memory=True)
    bot = Client("banall_bot", api_id=API_ID, api_hash=API_HASH,
                 bot_token=BOT_TOKEN, in_memory=True)

    await user.start()
    await bot.start()

    @bot.on_message(filters.private & filters.command("start") & filters.user(OWNER_ID))
    async def start_cmd(_, message):
        buttons = []
        async for dialog in user.get_dialogs():
            chat = dialog.chat
            if chat.type not in (ChatType.GROUP, ChatType.SUPERGROUP):
                continue
            try:
                member = await user.get_chat_member(chat.id, "me")
                if member.privileges and member.privileges.can_restrict_members:
                    buttons.append([InlineKeyboardButton(chat.title, callback_data=f"ban_{chat.id}")])
            except Exception:
                continue

        if not buttons:
            await message.reply_text("Koi group nahi mila jahan ban power ho.")
            return

        await message.reply_text(
            "Jis group ko khali karna hai, usko select karo:",
            reply_markup=InlineKeyboardMarkup(buttons),
        )

    @bot.on_callback_query(filters.user(OWNER_ID) & filters.regex(r"^ban_(-?\d+)$"))
    async def ban_callback(_, cq):
        chat_id = int(cq.matches[0].group(1))
        if chat_id in running:
            await cq.answer("Pehle se chal raha hai.", show_alert=True)
            return
        running.add(chat_id)
        await cq.answer("Shuru ho gaya.")
        status = await cq.message.reply_text("Shuru ho gaya...")

        async def notify(text):
            try:
                await status.edit_text(text)
            except Exception:
                pass

        try:
            await run_banall(user, chat_id, notify)
        except Exception as e:
            await notify(f"Error: {e}")
        finally:
            running.discard(chat_id)

    # Agar pichli baar beech me ruka tha, to wahi group apne aap resume ho
    resume_chat_id = load_state()
    if resume_chat_id:
        running.add(resume_chat_id)

        async def notify(text):
            try:
                await bot.send_message(OWNER_ID, text)
            except Exception:
                pass

        asyncio.create_task(run_banall(user, resume_chat_id, notify))

    print("Bot chal gaya.")
    await idle()
    await bot.stop()
    await user.stop()


if __name__ == "__main__":
    asyncio.run(main())
