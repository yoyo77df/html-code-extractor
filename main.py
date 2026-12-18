import logging
import io
import os
import re
import threading
from html import escape

import requests
import telebot
from PIL import Image, ImageDraw, ImageFilter
from telebot import types

BOT_TOKEN = os.environ.get("BOT_TOKEN", "")
ADMIN_CHAT_ID = 8794444015  # <--- Tomar Telegram Admin ID aikhane boshao (Integer format-e)
API_URL = "https://app-creator-x.ueu.workers.dev/api/v1/build"
BANNER_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "apk_converter_banner.png")

MAX_HTML_SIZE = 10 * 1024 * 1024
MAX_ZIP_SIZE = 10 * 1024 * 1024
MAX_ICON_SIZE = 6 * 1024 * 1024
MAX_ICON_PIXELS = 4_000_000
MAX_TOTAL_BODY = 16_842_752
MAX_TOTAL_FILES = MAX_TOTAL_BODY - 64 * 1024
MAX_APP_NAME_UTF16 = 80
MAX_APP_NAME_UTF8 = 120

# ----------------- PRICING PLANS & PAYMENT CONFIG -----------------
PRICING_PLANS = {
    "plan_1": {"name": "Starter Plan", "limit": 1, "price": 50, "desc": "Make 1 Android APK"},
    "plan_2": {"name": "Pro Plan", "limit": 5, "price": 200, "desc": "Make 5 Android APKs"},
    "plan_3": {"name": "Business Plan", "limit": 15, "price": 500, "desc": "Make 15 Android APKs"}
}

PAYMENT_METHODS = {
    "bkash": "bKash Personal: <code>01957941250</code> (Send Money / Cash In)",
    "nagad": "Nagad Personal: <code>01957941250</code> (Send Money)",
    "Binance Adrress ": "(Internation payment method only doller): <code>01900000000-1</code>"
}

# User database storage: {user_id: {"limit": int, "username": str, "name": str}}
USER_LIMITS = {} 
# ---------------------------------------------------------------------

logging.basicConfig(level=logging.INFO, format="%(asctime)s | %(levelname)s | %(message)s")
logger = logging.getLogger("apk_converter_bot")

if not BOT_TOKEN or ":" not in BOT_TOKEN:
    raise SystemExit("Set a valid BOT_TOKEN environment variable before running.")

bot = telebot.TeleBot(BOT_TOKEN, parse_mode="HTML")
sessions = {}


def ensure_banner():
    if os.path.exists(BANNER_PATH):
        return
    w, h = 1200, 675
    im = Image.new("RGB", (w, h), "#0a0f1d")
    px = im.load()
    for y in range(h):
        for x in range(w):
            t = (x / w + y / h) / 2
            px[x, y] = (int(10 + 15 * t), int(15 + 25 * t), int(40 + 60 * t))
    glow = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    gd = ImageDraw.Draw(glow)
    gd.ellipse((780, -140, 1300, 420), fill=(0, 229, 255, 85))
    gd.ellipse((-150, 430, 450, 1050), fill=(124, 77, 255, 70))
    glow = glow.filter(ImageFilter.GaussianBlur(80))
    im = Image.alpha_composite(im.convert("RGBA"), glow)
    d = ImageDraw.Draw(im)
    phone = (435, 85, 765, 590)
    d.rounded_rectangle(phone, radius=42, fill="#131b31", outline="#00e5ff", width=6)
    d.rounded_rectangle((458, 132, 742, 535), radius=14, fill="#070c1b")
    d.rounded_rectangle((555, 101, 645, 119), radius=9, fill="#00e5ff")
    d.ellipse((579, 551, 621, 593), fill="#00e5ff")
    d.rounded_rectangle((535, 230, 665, 390), radius=22, fill="#7c4dff")
    d.polygon([(600, 198), (646, 240), (554, 240)], fill="#00e5ff")
    d.line((574, 219, 560, 200), fill="#00e5ff", width=8)
    d.line((626, 219, 640, 200), fill="#00e5ff", width=8)
    im.convert("RGB").save(BANNER_PATH, "PNG", optimize=True)


def register_user(user):
    if user.id not in USER_LIMITS:
        USER_LIMITS[user.id] = {
            "limit": 0, 
            "username": user.username or "None", 
            "name": user.first_name or "User"
        }


def get_user_limit(user_id):
    if user_id not in USER_LIMITS:
        return 0
    return USER_LIMITS[user_id]["limit"]


def add_user_limit(user_id, amount):
    if user_id not in USER_LIMITS:
        USER_LIMITS[user_id] = {"limit": 0, "username": "Unknown", "name": "User"}
    USER_LIMITS[user_id]["limit"] += amount
    
    # Notify User automatically
    try:
        bot.send_message(
            user_id, 
            f"🎉 <b>Congratulations!</b>\n\n"
            f"Admin has added <b>{amount} APK build limit</b> to your account.\n"
            f"📉 Total Available Limit: <b>{USER_LIMITS[user_id]['limit']} Builds</b>\n\n"
            "<i>You can now create your Android applications! Click /start to begin.</i>"
        )
    except Exception as exc:
        logger.error(f"Failed to notify user {user_id}: {exc}")


def deduct_user_limit(user_id):
    if user_id in USER_LIMITS and USER_LIMITS[user_id]["limit"] > 0:
        USER_LIMITS[user_id]["limit"] -= 1


def kb_main_menu(user_id):
    limit = get_user_limit(user_id)
    kb = types.InlineKeyboardMarkup(row_width=2)
    kb.add(types.InlineKeyboardButton(f"⚡ Create APK (Limit: {limit})", callback_data="menu:new"))
    kb.add(types.InlineKeyboardButton("💎 Buy Plans / Packages", callback_data="menu:plans"))
    kb.add(
        types.InlineKeyboardButton("📖 How It Works", callback_data="menu:help"),
        types.InlineKeyboardButton("ℹ️ About Studio", callback_data="menu:about"),
    )
    if user_id == ADMIN_CHAT_ID:
        kb.add(types.InlineKeyboardButton("🛠️ Admin Panel", callback_data="admin:panel"))
    return kb


def kb_admin_panel():
    kb = types.InlineKeyboardMarkup(row_width=1)
    kb.add(types.InlineKeyboardButton("👥 View All Users & Limits", callback_data="admin:users"))
    kb.add(types.InlineKeyboardButton("➕ Add Limit to User", callback_data="admin:add"))
    kb.add(types.InlineKeyboardButton("◀ Back to Main Menu", callback_data="menu:home"))
    return kb


def kb_plans_menu():
    kb = types.InlineKeyboardMarkup(row_width=1)
    for p_id, p_info in PRICING_PLANS.items():
        text = f"📦 {p_info['name']} — {p_info['price']} BDT ({p_info['limit']} APKs)"
        kb.add(types.InlineKeyboardButton(text, callback_data=f"buy:{p_id}"))
    kb.add(types.InlineKeyboardButton("◀ Back to Menu", callback_data="menu:home"))
    return kb


def kb_payment_methods(plan_id):
    kb = types.InlineKeyboardMarkup(row_width=2)
    for m_key in PAYMENT_METHODS.keys():
        kb.add(types.InlineKeyboardButton(f"💳 Pay via {m_key.upper()}", callback_data=f"pay:{plan_id}:{m_key}"))
    kb.add(types.InlineKeyboardButton("◀ Back to Plans", callback_data="menu:plans"))
    return kb


def kb_cancel():
    kb = types.InlineKeyboardMarkup()
    kb.add(types.InlineKeyboardButton("❌ Cancel Operation", callback_data="flow:cancel"))
    return kb


def kb_back():
    kb = types.InlineKeyboardMarkup()
    kb.add(types.InlineKeyboardButton("◀ Back to Main Menu", callback_data="menu:home"))
    return kb


def kb_confirm():
    kb = types.InlineKeyboardMarkup(row_width=2)
    kb.add(
        types.InlineKeyboardButton("🚀 Build APK Now", callback_data="flow:build"),
        types.InlineKeyboardButton("✏️ Change Name", callback_data="flow:rename"),
    )
    kb.add(types.InlineKeyboardButton("❌ Cancel", callback_data="flow:cancel"))
    return kb


def kb_bg_remove_options():
    kb = types.InlineKeyboardMarkup(row_width=2)
    kb.add(
        types.InlineKeyboardButton("✨ Yes, Remove BG", callback_data="bg:yes"),
        types.InlineKeyboardButton("📌 No, Keep Original", callback_data="bg:no"),
    )
    kb.add(types.InlineKeyboardButton("❌ Cancel", callback_data="flow:cancel"))
    return kb


def progress(step, label):
    cells = ["🟢" if i < step else ("🔷" if i == step else "⚪") for i in range(5)]
    return f"<b>🛠️ APK STUDIO • STEP {step + 1}/5</b>\n<code>[ {label.upper()} ]</code>\n{'  '.join(cells)}\n\n"


def reset(chat_id):
    sessions.pop(chat_id, None)


def safe_name(value):
    return escape(value or "")


def sanitize_filename(name):
    return re.sub(r'[\\/*?:"<>| ]', "_", name)


def validate_app_name(value):
    value = (value or "").strip()
    if not value:
        return "App name cannot be empty."
    utf16_units = len(value.encode("utf-16-le")) // 2
    utf8_bytes = len(value.encode("utf-8"))
    if utf16_units > MAX_APP_NAME_UTF16:
        return f"Name is too long ({utf16_units}/80 UTF-16 units)."
    if utf8_bytes > MAX_APP_NAME_UTF8:
        return f"Name size exceeds limit ({utf8_bytes}/120 UTF-8 bytes)."
    if any(ord(char) < 32 or 127 <= ord(char) <= 159 for char in value):
        return "Control characters are not allowed in app name."
    return None


def validate_icon(content):
    if not content:
        return "The icon file is empty."
    try:
        with Image.open(io.BytesIO(content)) as image:
            if image.format not in ("PNG", "JPEG"):
                return "Only PNG and JPEG formats are supported for icons."
            width, height = image.size
            if width * height > MAX_ICON_PIXELS:
                return "Image resolution is too large (Max 4 Megapixels)."
            if image.format == "PNG" and image.info.get("interlace"):
                return "Interlaced PNG is not supported. Please use standard PNG."
    except Exception:
        return "Invalid image file or corrupted data."
    return None


def process_icon_image(content, remove_bg=False):
    try:
        img = Image.open(io.BytesIO(content)).convert("RGBA")
        if remove_bg:
            data = img.getdata()
            new_data = []
            corner_color = data[0]
            for item in data:
                if abs(item[0] - corner_color[0]) < 30 and abs(item[1] - corner_color[1]) < 30 and abs(item[2] - corner_color[2]) < 30:
                    new_data.append((255, 255, 255, 0))
                else:
                    new_data.append(item)
            img.putdata(new_data)

        size = max(img.size)
        square_img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
        offset = ((size - img.width) // 2, (size - img.height) // 2)
        square_img.paste(img, offset)
        square_img = square_img.resize((512, 512), Image.Resampling.LANCZOS)
        
        output = io.BytesIO()
        square_img.convert("RGB" if not remove_bg else "RGBA").save(output, format="PNG")
        output.seek(0)
        return output.read()
    except Exception as exc:
        logger.error(f"Image processing error: {exc}")
        return content


def send_home(chat_id, user, intro=True):
    register_user(user)
    limit = get_user_limit(user.id)
    text = (
        "<b>🌟 APK CONVERTER STUDIO</b>\n"
        "━━━━━━━━━━━━━━━━━━━━━━\n"
        f"👤 <b>Your Account Limit:</b> <code>{limit} APK Builds</code>\n"
        "🌐 <b>Source:</b> Website HTML / ZIP Bundle\n"
        "📱 <b>Target:</b> Android Application Package (APK)\n\n"
        "Transform any web project into a fully functional native Android app in seconds.\n\n"
        "<i>⚡ Fast • Secure • Automated</i>"
        if intro else
        f"<b>🌟 APK CONVERTER STUDIO DASHBOARD</b>\n👤 <b>Limit:</b> <code>{limit} Builds</code>\n\nChoose an option below:"
    )
    if os.path.exists(BANNER_PATH):
        with open(BANNER_PATH, "rb") as photo:
            bot.send_photo(chat_id, photo, caption=text, reply_markup=kb_main_menu(user.id))
    else:
        bot.send_message(chat_id, text, reply_markup=kb_main_menu(user.id))


def edit_ui_message(message, text, markup=None):
    try:
        if message.content_type == "photo":
            bot.edit_message_caption(text, message.chat.id, message.message_id, reply_markup=markup)
        else:
            bot.edit_message_text(text, message.chat.id, message.message_id, reply_markup=markup)
    except Exception as exc:
        logger.debug("UI update skipped: %s", exc)


def flow_screen(chat_id, text, markup=None, source=None):
    session = sessions.get(chat_id)
    if session is None:
        return None
    msg = source
    if msg is None:
        msg = bot.send_message(chat_id, text, reply_markup=markup)
    elif msg.content_type == "photo":
        bot.edit_message_caption(text, chat_id, msg.message_id, reply_markup=markup)
    else:
        bot.edit_message_text(text, chat_id, msg.message_id, reply_markup=markup)
    session["ui_message"] = msg
    return msg


def flow_next(chat_id, text, handler, *args, source=None, markup=None):
    msg = flow_screen(chat_id, text, markup or kb_cancel(), source=source)
    bot.register_next_step_handler(msg, handler, *args)
    return msg


def api_error_message(resp):
    try:
        payload = resp.json()
        detail = payload.get("error", resp.text)
    except ValueError:
        detail = resp.text or f"HTTP {resp.status_code}"
    advice = {
        400: "Please verify your app name and uploaded files.",
        413: "Uploaded files are too large for the build server.",
        415: "File format was rejected by the compiler.",
        429: "Rate limit reached. Please wait a moment.",
        500: "Remote build server error. Try again with smaller assets.",
    }.get(resp.status_code, "Please check your inputs and try again.")
    return f"<code>{escape(str(detail))}</code>\n\n💡 <i>Advice: {advice}</i>"


def animate_build(message, stop_event):
    frames = ["⠋", "⠙", "⠹", "⠸", "⠼", "⠴", "⠦", "⠧", "⠇", "⠏"]
    stages = [
        ("Uploading website resources", "📤", 20),
        ("Configuring WebView container", "🧩", 45),
        ("Compiling Android package", "⚙️", 70),
        ("Signing test build securely", "🔐", 88),
        ("Finalizing APK export", "📦", 96),
    ]
    index = 0
    while not stop_event.is_set():
        label, icon, percent = stages[index % len(stages)]
        filled = max(1, percent // 10)
        bar = "█" * filled + "▒" * (10 - filled)
        text = (
            f"<b>{frames[index % len(frames)]} COMPILING YOUR APPLICATION</b>\n"
            "━━━━━━━━━━━━━━━━━━━━━━\n"
            f"{icon} <b>{label}</b>\n"
            f"<code>[{bar}] {percent}%</code>\n\n"
            "☕ <i>Please wait while our build pipeline processes your app…</i>"
        )
        edit_ui_message(message, text)
        index += 1
        stop_event.wait(1.5)


HELP_TEXT = (
    "<b>📖 How APK Converter Works</b>\n\n"
    "<b>1. Check Limit:</b> Ensure you have available APK build limits. Buy plans if 0.\n"
    "<b>2. App Name:</b> Give your app a unique custom name (up to 80 chars).\n"
    "<b>3. Website Source:</b> Upload a single <code>.html</code> file or a <code>.zip</code> package.\n"
    "<b>4. App Icon:</b> Upload a PNG or JPEG image with optional background removal.\n"
    "<b>5. Build & Download:</b> Compile instantly into an Android APK!\n\n"
    "⚠️ <i>Generated APKs are test builds signed with temporary keys.</i>"
)

ABOUT_TEXT = (
    "<b>ℹ️ About APK Converter Studio</b>\n\n"
    "A robust Telegram utility designed to convert web pages into native Android apps effortlessly.\n\n"
    "• <b>Supported Formats:</b> HTML, HTM, ZIP, PNG, JPEG\n"
    "• <b>Compatibility:</b> Android 6.0+ devices\n"
)


@bot.message_handler(commands=["start", "menu"])
def cmd_start(message):
    reset(message.chat.id)
    send_home(message.chat.id, message.from_user)


@bot.message_handler(commands=["help"])
def cmd_help(message):
    bot.send_message(message.chat.id, HELP_TEXT, reply_markup=kb_back())


@bot.message_handler(commands=["cancel"])
def cmd_cancel(message):
    reset(message.chat.id)
    bot.send_message(message.chat.id, "❌ <b>Operation Cancelled</b>\n\nSession cache has been cleared.", reply_markup=kb_main_menu(message.from_user.id))


@bot.message_handler(commands=["adminpanel", "admin"])
def cmd_admin_panel(message):
    if message.from_user.id != ADMIN_CHAT_ID:
        bot.send_message(message.chat.id, "⚠️ You are not authorized to use the admin panel.")
        return
    
    total_users = len(USER_LIMITS)
    text = (
        "<b>🛠️ ADMIN CONTROL PANEL</b>\n"
        "━━━━━━━━━━━━━━━━━━━━━━\n"
        f"👥 <b>Total Registered Users:</b> <code>{total_users}</code>\n\n"
        "Select an administrative action below:"
    )
    bot.send_message(message.chat.id, text, reply_markup=kb_admin_panel())


@bot.message_handler(commands=["addlimit"])
def cmd_add_limit(message):
    if message.from_user.id != ADMIN_CHAT_ID:
        return
    try:
        parts = message.text.split()
        target_uid = int(parts[1])
        amount = int(parts[2])
        add_user_limit(target_uid, amount)
        bot.send_message(message.chat.id, f"✅ Successfully added {amount} APK limit to User ID: <code>{target_uid}</code>.")
    except Exception:
        bot.send_message(message.chat.id, "⚠️ Usage: <code>/addlimit user_id amount</code>")


@bot.callback_query_handler(func=lambda c: c.data == "admin:panel")
def cb_admin_panel(call):
    if call.from_user.id != ADMIN_CHAT_ID:
        bot.answer_callback_query(call.id, "Unauthorized!", show_alert=True)
        return
    bot.answer_callback_query(call.id)
    total_users = len(USER_LIMITS)
    text = (
        "<b>🛠️ ADMIN CONTROL PANEL</b>\n"
        "━━━━━━━━━━━━━━━━━━━━━━\n"
        f"👥 <b>Total Registered Users:</b> <code>{total_users}</code>\n\n"
        "Select an administrative action below:"
    )
    if call.message.content_type == "photo":
        bot.edit_message_caption(text, call.message.chat.id, call.message.message_id, reply_markup=kb_admin_panel())
    else:
        bot.edit_message_text(text, call.message.chat.id, call.message.message_id, reply_markup=kb_admin_panel())


@bot.callback_query_handler(func=lambda c: c.data == "admin:users")
def cb_admin_users(call):
    if call.from_user.id != ADMIN_CHAT_ID:
        bot.answer_callback_query(call.id, "Unauthorized!", show_alert=True)
        return
    bot.answer_callback_query(call.id)
    
    if not USER_LIMITS:
        user_list_text = "No users found in the system yet."
    else:
        user_list_text = "<b>📋 Registered Users List:</b>\n\n"
        for uid, data in USER_LIMITS.items():
            user_list_text += f"👤 <b>{escape(data['name'])}</b> (@{escape(data['username'])})\n"
            user_list_text += f"   • ID: <code>{uid}</code> | Limit: <b>{data['limit']}</b>\n\n"
            
    kb = types.InlineKeyboardMarkup()
    kb.add(types.InlineKeyboardButton("◀ Back to Admin Panel", callback_data="admin:panel"))
    
    if call.message.content_type == "photo":
        bot.edit_message_caption(user_list_text, call.message.chat.id, call.message.message_id, reply_markup=kb)
    else:
        bot.edit_message_text(user_list_text, call.message.chat.id, call.message.message_id, reply_markup=kb)


@bot.callback_query_handler(func=lambda c: c.data == "admin:add")
def cb_admin_add_prompt(call):
    if call.from_user.id != ADMIN_CHAT_ID:
        bot.answer_callback_query(call.id, "Unauthorized!", show_alert=True)
        return
    bot.answer_callback_query(call.id)
    
    msg = bot.send_message(call.message.chat.id, "➕ <b>Add Limit to User</b>\n\nSend the user ID and amount in this format:\n<code>user_id amount</code>\n\n<i>Example: <code>123456789 5</code></i>", reply_markup=kb_cancel())
    bot.register_next_step_handler(msg, process_admin_add_limit)


def process_admin_add_limit(message):
    if message.from_user.id != ADMIN_CHAT_ID:
        return
    try:
        parts = message.text.split()
        target_uid = int(parts[0])
        amount = int(parts[1])
        add_user_limit(target_uid, amount)
        bot.send_message(message.chat.id, f"✅ Successfully added {amount} APK limit to User ID: <code>{target_uid}</code>.", reply_markup=kb_admin_panel())
    except Exception:
        msg = bot.send_message(message.chat.id, "⚠️ Invalid format. Send like this:\n<code>user_id amount</code> (e.g. <code>123456789 5</code>):", reply_markup=kb_cancel())
        bot.register_next_step_handler(msg, process_admin_add_limit)


@bot.callback_query_handler(func=lambda c: c.data == "menu:home")
def cb_home(call):
    reset(call.message.chat.id)
    bot.answer_callback_query(call.id)
    register_user(call.from_user)
    limit = get_user_limit(call.from_user.id)
    text = f"<b>🌟 APK CONVERTER STUDIO DASHBOARD</b>\n👤 <b>Limit:</b> <code>{limit} Builds</code>\n\nChoose an option below:"
    if call.message.content_type == "photo":
        bot.edit_message_caption(text, call.message.chat.id, call.message.message_id, reply_markup=kb_main_menu(call.from_user.id))
    else:
        bot.edit_message_text(text, call.message.chat.id, call.message.message_id, reply_markup=kb_main_menu(call.from_user.id))


@bot.callback_query_handler(func=lambda c: c.data == "menu:plans")
def cb_plans(call):
    bot.answer_callback_query(call.id)
    text = (
        "<b>💎 UPGRADE YOUR PLAN & BUY APK LIMITS</b>\n"
        "━━━━━━━━━━━━━━━━━━━━━━━━━━━━\n"
        "Select a package below to purchase build limits and start creating Android apps instantly:\n\n"
        "<i>Choose your package:</i>"
    )
    if call.message.content_type == "photo":
        bot.edit_message_caption(text, call.message.chat.id, call.message.message_id, reply_markup=kb_plans_menu())
    else:
        bot.edit_message_text(text, call.message.chat.id, call.message.message_id, reply_markup=kb_plans_menu())


@bot.callback_query_handler(func=lambda c: c.data.startswith("buy:"))
def cb_buy_plan(call):
    bot.answer_callback_query(call.id)
    plan_id = call.data.split(":")[1]
    plan = PRICING_PLANS.get(plan_id)
    if not plan:
        return
    
    text = (
        f"<b>💎 Selected Package: {plan['name']}</b>\n"
        "━━━━━━━━━━━━━━━━━━━━━━━━━━━━\n"
        f"📦 <b>Package Details:</b> {plan['desc']}\n"
        f"💰 <b>Price:</b> <code>{plan['price']} BDT</code>\n\n"
        "<b>Select your payment method below:</b>"
    )
    if call.message.content_type == "photo":
        bot.edit_message_caption(text, call.message.chat.id, call.message.message_id, reply_markup=kb_payment_methods(plan_id))
    else:
        bot.edit_message_text(text, call.message.chat.id, call.message.message_id, reply_markup=kb_payment_methods(plan_id))


@bot.callback_query_handler(func=lambda c: c.data.startswith("pay:"))
def cb_select_payment(call):
    bot.answer_callback_query(call.id)
    _, plan_id, method_key = call.data.split(":")
    plan = PRICING_PLANS.get(plan_id)
    method_info = PAYMENT_METHODS.get(method_key)
    
    sessions[call.message.chat.id] = {"pending_plan": plan, "pending_method": method_key}
    
    text = (
        f"<b>💳 Payment Instructions ({method_key.upper()})</b>\n"
        "━━━━━━━━━━━━━━━━━━━━━━━━━━━━\n"
        f"📦 <b>Package:</b> {plan['name']} ({plan['price']} BDT)\n\n"
        f"👉 Send money to this number:\n{method_info}\n\n"
        "⚠️ <b>Important:</b> After sending money, please send your <b>Transaction ID (TrxID)</b> or a payment screenshot (SS) here in chat."
    )
    msg = bot.send_message(call.message.chat.id, text, reply_markup=kb_cancel())
    bot.register_next_step_handler(msg, process_payment_proof, plan, method_key)


def process_payment_proof(message, plan, method_key):
    chat_id = message.chat.id
    user = message.from_user
    
    if not message.text and not message.photo:
        msg = bot.send_message(chat_id, "⚠️ Please send a valid Transaction ID text or Payment Screenshot (SS):", reply_markup=kb_cancel())
        bot.register_next_step_handler(msg, process_payment_proof, plan, method_key)
        return

    proof_type = "Photo (Screenshot)" if message.photo else f"Text (TrxID): {message.text}"
    
    admin_text = (
        "<b>🔔 NEW PAYMENT VERIFICATION REQUEST</b>\n"
        "━━━━━━━━━━━━━━━━━━━━━━━━━━━━\n"
        f"👤 <b>User Name:</b> {escape(user.first_name)} (@{escape(user.username or 'None')})\n"
        f"🆔 <b>User ID:</b> <code>{user.id}</code>\n"
        f"📦 <b>Package:</b> {plan['name']} ({plan['price']} BDT)\n"
        f"💳 <b>Method:</b> {method_key.upper()}\n"
        f"📎 <b>Proof Type:</b> {proof_type}\n\n"
        f"👉 <i>To approve and notify user, use command:\n<code>/addlimit {user.id} {plan['limit']}</code></i>"
    )
    
    try:
        if message.photo:
            photo_id = message.photo[-1].file_id
            bot.send_photo(ADMIN_CHAT_ID, photo_id, caption=admin_text)
        else:
            bot.send_message(ADMIN_CHAT_ID, admin_text)
    except Exception as exc:
        logger.error(f"Failed to send payment proof to admin: {exc}")

    bot.send_message(
        chat_id, 
        "✅ <b>Payment Proof Submitted Successfully!</b>\n\n"
        "Your payment has been forwarded to the admin for verification. Once verified, your APK limit will be added automatically and you will be notified.\n\n"
        "Thank you!", 
        reply_markup=kb_main_menu(chat_id)
    )
    sessions.pop(chat_id, None)


@bot.callback_query_handler(func=lambda c: c.data == "menu:help")
def cb_help(call):
    bot.answer_callback_query(call.id)
    if call.message.content_type == "photo":
        bot.edit_message_caption(HELP_TEXT, call.message.chat.id, call.message.message_id, reply_markup=kb_back())
    else:
        bot.edit_message_text(HELP_TEXT, call.message.chat.id, call.message.message_id, reply_markup=kb_back())


@bot.callback_query_handler(func=lambda c: c.data == "menu:about")
def cb_about(call):
    bot.answer_callback_query(call.id)
    if call.message.content_type == "photo":
        bot.edit_message_caption(ABOUT_TEXT, call.message.chat.id, call.message.message_id, reply_markup=kb_back())
    else:
        bot.edit_message_text(ABOUT_TEXT, call.message.chat.id, call.message.message_id, reply_markup=kb_back())


@bot.callback_query_handler(func=lambda c: c.data == "menu:new")
def cb_new(call):
    chat_id = call.message.chat.id
    user_id = call.from_user.id
    current_limit = get_user_limit(user_id)
    if current_limit <= 0:
        bot.answer_callback_query(call.id, "Limit finished! Please buy a plan first.", show_alert=True)
        text = "<b>💎 Your APK build limit is 0!</b>\nPlease purchase a package to start building apps:"
        if call.message.content_type == "photo":
            bot.edit_message_caption(text, chat_id, call.message.message_id, reply_markup=kb_plans_menu())
        else:
            bot.edit_message_text(text, chat_id, call.message.message_id, reply_markup=kb_plans_menu())
        return

    bot.answer_callback_query(call.id)
    start_flow(chat_id, edit=call.message)


@bot.callback_query_handler(func=lambda c: c.data == "flow:cancel")
def cb_cancel(call):
    reset(call.message.chat.id)
    bot.answer_callback_query(call.id, "Cancelled")
    try:
        register_user(call.from_user)
        text = f"❌ <b>Operation Cancelled</b>\n👤 <b>Limit:</b> <code>{get_user_limit(call.from_user.id)}</code>\n\nReturn to main menu:"
        if call.message.content_type == "photo":
            bot.edit_message_caption(text, call.message.chat.id, call.message.message_id, reply_markup=kb_main_menu(call.from_user.id))
        else:
            bot.edit_message_text(text, call.message.chat.id, call.message.message_id, reply_markup=kb_main_menu(call.from_user.id))
    except Exception:
        bot.send_message(call.message.chat.id, "❌ <b>Cancelled</b>", reply_markup=kb_main_menu(call.from_user.id))


@bot.callback_query_handler(func=lambda c: c.data == "flow:rename")
def cb_rename(call):
    chat_id = call.message.chat.id
    if chat_id not in sessions:
        bot.answer_callback_query(call.id, "Session expired. Start again.")
        return
    bot.answer_callback_query(call.id)
    sessions[chat_id]["ui_message"] = call.message
    flow_next(chat_id, progress(0, "App Name") + "📛 <b>Enter your new app name:</b>\n\nKeep it between 1-80 characters.", step_app_name, True)


@bot.callback_query_handler(func=lambda c: c.data.startswith("bg:"))
def cb_bg_option(call):
    chat_id = call.message.chat.id
    if chat_id not in sessions or "raw_icon" not in sessions[chat_id]:
        bot.answer_callback_query(call.id, "Session expired. Please restart.")
        return
    
    bot.answer_callback_query(call.id)
    remove_bg = (call.data == "bg:yes")
    sessions[chat_id]["remove_bg"] = remove_bg
    
    raw_name, raw_bytes = sessions[chat_id]["raw_icon"]
    processed_bytes = process_icon_image(raw_bytes, remove_bg=remove_bg)
    sessions[chat_id]["icon"] = (raw_name, processed_bytes)
    
    show_confirmation(chat_id)


@bot.callback_query_handler(func=lambda c: c.data == "flow:build")
def cb_build(call):
    chat_id = call.message.chat.id
    user_id = call.from_user.id
    if chat_id not in sessions or "icon" not in sessions[chat_id]:
        bot.answer_callback_query(call.id, "Session expired. Start again.")
        return
        
    if get_user_limit(user_id) <= 0:
        bot.answer_callback_query(call.id, "Your limit is exhausted!", show_alert=True)
        return

    bot.answer_callback_query(call.id, "Build initiated")
    sessions[chat_id]["ui_message"] = call.message
    flow_screen(chat_id, progress(4, "Compile") + "⚙️ <b>Compiling your application…</b>\n\n<i>Please wait while the server packages your app.</i>", source=call.message)
    threading.Thread(target=build_apk, args=(chat_id, user_id), daemon=True).start()


def start_flow(chat_id, edit=None):
    sessions[chat_id] = {}
    text = progress(0, "App Name") + "📛 <b>What should your app be called?</b>\n\nSend your desired app name (This will be used for your APK file output)."
    flow_next(chat_id, text, step_app_name, source=edit)


def step_app_name(message, rename=False):
    chat_id = message.chat.id
    if chat_id not in sessions:
        return
    name = (message.text or "").strip()
    name_error = validate_app_name(name)
    if name_error:
        flow_next(chat_id, progress(0, "App Name") + f"⚠️ <b>Invalid Name</b>\n\n{escape(name_error)}\n\nPlease try again:", step_app_name, rename)
        return
    sessions[chat_id]["app_name"] = name
    if rename:
        show_confirmation(chat_id)
        return
    flow_next(chat_id, progress(1, "Website Source") + f"✅ App Name saved: <b>{safe_name(name)}</b>\n\n📄 <b>Upload your website source</b>\nSend an <code>.html</code>, <code>.htm</code>, or <code>.zip</code> file.", step_html_file)


def step_html_file(message):
    chat_id = message.chat.id
    if chat_id not in sessions:
        return
    if not message.document:
        flow_next(chat_id, progress(1, "Website Source") + "⚠️ <b>File Required</b>\n\nPlease upload your website as a document file:", step_html_file)
        return
    doc = message.document
    filename = doc.file_name or "index.html"
    ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    if ext not in ("html", "htm", "zip"):
        flow_next(chat_id, progress(1, "Website Source") + "⚠️ <b>Unsupported Format</b>\n\nSend only <code>.html</code>, <code>.htm</code>, or <code>.zip</code> files:", step_html_file)
        return
    limit = MAX_ZIP_SIZE if ext == "zip" else MAX_HTML_SIZE
    if doc.file_size and doc.file_size > limit:
        flow_next(chat_id, progress(1, "Website Source") + f"⚠️ <b>File Too Large</b>\n\nMax allowed size is {limit // (1024*1024)}MB. Send a smaller file:", step_html_file)
        return
    try:
        info = bot.get_file(doc.file_id)
        content = bot.download_file(info.file_path)
    except Exception as exc:
        logger.exception("Website download failed")
        flow_next(chat_id, progress(1, "Website Source") + f"⚠️ <b>Download Failed</b>\n\n{escape(str(exc))}\n\nPlease try again:", step_html_file)
        return
    sessions[chat_id]["html"] = (filename, content)
    flow_next(chat_id, progress(2, "App Icon") + f"✅ Source received: <code>{escape(filename)}</code>\n\n🖼️ <b>Upload your app icon image</b>\nSend a PNG or JPEG image (max 6MB).", step_icon_file)


def step_icon_file(message):
    chat_id = message.chat.id
    if chat_id not in sessions:
        return
    filename = "icon.jpg"
    if message.document:
        doc = message.document
        filename = doc.file_name or "icon.png"
        ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
        if ext not in ("png", "jpg", "jpeg"):
            flow_next(chat_id, progress(2, "App Icon") + "⚠️ <b>Unsupported Icon Format</b>\n\nPlease send a valid PNG or JPEG image:", step_icon_file)
            return
        if doc.file_size and doc.file_size > MAX_ICON_SIZE:
            flow_next(chat_id, progress(2, "App Icon") + "⚠️ <b>Icon Too Large</b>\n\nMaximum size is 6MB. Send a smaller file:", step_icon_file)
            return
        file_id = doc.file_id
    elif message.photo:
        file_id = message.photo[-1].file_id
    else:
        flow_next(chat_id, progress(2, "App Icon") + "⚠️ <b>Icon Required</b>\n\nPlease send a PNG or JPEG image:", step_icon_file)
        return
    try:
        info = bot.get_file(file_id)
        content = bot.download_file(info.file_path)
    except Exception as exc:
        logger.exception("Icon download failed")
        flow_next(chat_id, progress(2, "App Icon") + f"⚠️ <b>Download Failed</b>\n\n{escape(str(exc))}\n\nPlease try again:", step_icon_file)
        return
    if len(content) > MAX_ICON_SIZE:
        flow_next(chat_id, progress(2, "App Icon") + "⚠️ <b>Icon Too Large</b>\n\nMaximum size is 6MB. Send a smaller file:", step_icon_file)
        return
    icon_error = validate_icon(content)
    if icon_error:
        flow_next(chat_id, progress(2, "App Icon") + f"⚠️ <b>Invalid Icon</b>\n\n{escape(icon_error)}\n\nPlease send another image:", step_icon_file)
        return
    
    sessions[chat_id]["raw_icon"] = (filename, content)
    
    text = (
        progress(2, "Icon Options") +
        "🖼️ <b>Icon Background Processing</b>\n\n"
        "Would you like the bot to automatically remove the background from your icon for a clean transparent look, or keep it as-is?\n\n"
        "<i>(Note: If declined, your image will be 100% accurately formatted and fitted to standard launcher specs).</i>"
    )
    flow_screen(chat_id, text, kb_bg_remove_options())


def show_confirmation(chat_id):
    session = sessions[chat_id]
    html_name, html_bytes = session["html"]
    icon_name, icon_bytes = session["icon"]
    bg_status = "Enabled ✨" if session.get("remove_bg") else "Disabled (Kept Original) 📌"
    
    text = (
        progress(3, "Review & Build") + "<b>📋 Build Configuration Summary</b>\n\n"
        f"📛 <b>App Name:</b> {safe_name(session['app_name'])}\n"
        f"📄 <b>Website Source:</b> <code>{escape(html_name)}</code> ({len(html_bytes):,} bytes)\n"
        f"🖼️ <b>App Icon:</b> <code>{escape(icon_name)}</code> ({bg_status})\n\n"
        "Everything is configured successfully. Ready to compile your APK?"
    )
    flow_screen(chat_id, text, kb_confirm())


def build_apk(chat_id, user_id):
    session = sessions.get(chat_id)
    if not session:
        return
    ui_message = session.get("ui_message")
    stop_event = threading.Event()
    animation_thread = threading.Thread(target=animate_build, args=(ui_message, stop_event), daemon=True) if ui_message else None
    if animation_thread:
        animation_thread.start()
        
    app_name = session["app_name"]
    html_name, html_bytes = session["html"]
    icon_name, icon_bytes = session["icon"]
    
    html_mime = "application/zip" if html_name.lower().endswith(".zip") else "text/html"
    icon_mime = "image/png"
    
    files = {"html": (html_name, html_bytes, html_mime), "icon": (icon_name, icon_bytes, icon_mime)}
    try:
        resp = requests.post(API_URL, data={"app_name": app_name}, files=files, timeout=120)
        stop_event.set()
        if animation_thread:
            animation_thread.join(timeout=2)
            
        content_type = resp.headers.get("Content-Type", "")
        if resp.status_code == 200 and "application/vnd.android.package-archive" in content_type:
            deduct_user_limit(user_id)
            
            edit_ui_message(ui_message, "<b>✅ BUILD COMPLETE!</b>\n\n📦 Your APK is ready. Delivering file now…") if ui_message else None
            
            safe_apk_title = sanitize_filename(app_name)
            apk_filename = f"{safe_apk_title}.apk"
            
            bot.send_document(
                chat_id, 
                (apk_filename, resp.content), 
                caption=f"🎉 <b>Build Successful!</b>\n\n✅ <code>{escape(apk_filename)}</code> is ready to install.\n📉 Remaining Limit: <b>{get_user_limit(user_id)}</b>\n\n⚠️ <i>Test build only — signed with temporary key.</i>", 
                reply_markup=kb_main_menu(user_id)
            )
        else:
            err_text = f"❌ <b>BUILD FAILED</b> ({resp.status_code})\n\n{api_error_message(resp)}"
            if ui_message:
                edit_ui_message(ui_message, err_text, kb_main_menu(user_id))
            else:
                bot.send_message(chat_id, err_text, reply_markup=kb_main_menu(user_id))
    except requests.RequestException as exc:
        logger.exception("Build API request failed")
        stop_event.set()
        if animation_thread:
            animation_thread.join(timeout=2)
        err_text = f"❌ <b>BUILD SERVICE UNAVAILABLE</b>\n\n<code>{escape(str(exc))}</code>\n\nPlease try again later."
        if ui_message:
            edit_ui_message(ui_message, err_text, kb_main_menu(user_id))
        else:
            bot.send_message(chat_id, err_text, reply_markup=kb_main_menu(user_id))
    finally:
        stop_event.set()
        reset(chat_id)


@bot.message_handler(func=lambda m: True, content_types=["text", "document", "photo"])
def fallback(message):
    bot.send_message(message.chat.id, "Please select an option from the menu or use /cancel to reset:", reply_markup=kb_main_menu(message.from_user.id))


if __name__ == "__main__":
    ensure_banner()
    logger.info("APK Converter Studio starting up…")
    bot.infinity_polling(skip_pending=True, timeout=30, long_polling_timeout=30)
