"""
BOT-FACTORY v9.0 — НЕУБИВАЕМАЯ ВЕРСИЯ
OpenRouter → Mistral → DeepSeek → Qwen → Шаблон
Уведомления о статусе генерации
Эксклюзивно для создателя @ebat_ya_beliy
"""
import asyncio, logging, zipfile, io, re, os, json, sqlite3
from datetime import datetime
from aiogram import Bot, Dispatcher, types, F
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import Message, PreCheckoutQuery, LabeledPrice, CallbackQuery
from configparser import ConfigParser
from openai import AsyncOpenAI
from aiohttp import web
import requests

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger(__name__)

config = ConfigParser()
config.read(os.path.join(os.path.dirname(__file__), "config.ini"))

def _get_config(section, key, env_var, fallback=None):
    val = os.getenv(env_var)
    if val:
        return val
    try:
        return config.get(section, key, fallback=fallback)
    except Exception:
        return fallback

TOKEN = _get_config("BOT", "TOKEN", "BOT_TOKEN")
ADMIN_ID = int(_get_config("BOT", "ADMIN_ID", "ADMIN_ID", fallback="0"))
SELLER_USERNAME = _get_config("BOT", "SELLER_USERNAME", "SELLER_USERNAME", fallback="support").lstrip("@")
OPENROUTER_KEY = _get_config("OPENROUTER", "API_KEY", "OPENROUTER_API_KEY", fallback="")
MISTRAL_KEY = _get_config("BACKUP_AI", "MISTRAL_KEY", "MISTRAL_API_KEY", fallback="")
DEEPSEEK_KEY = _get_config("BACKUP_AI", "DEEPSEEK_KEY", "DEEPSEEK_API_KEY", fallback="")
QWEN_KEY = _get_config("BACKUP_AI", "QWEN_KEY", "QWEN_API_KEY", fallback="")

DEFAULT_MODELS = [
    "google/gemma-4-31b-it:free",
    "google/gemma-4-26b-a4b-it:free",
    "z-ai/glm-5.3:free",
    "nvidia/nemotron-3.5-super-vl:free",
    "liquid/lfm-3-1.7b:free",
    "particle-ai/particle-1:free",
    "recursive/flint-v1.1:free",
    "prime-intellect/intellect-4:free",
]

MODEL_LIST_FILE = os.path.join(os.path.dirname(__file__), "working_models.json")
DB_FILE = os.path.join(os.path.dirname(__file__), "botfactory.db")

# === БАЗА ДАННЫХ ===
def init_db():
    conn = sqlite3.connect(DB_FILE)
    c = conn.cursor()
    c.execute("""CREATE TABLE IF NOT EXISTS users (
        user_id INTEGER PRIMARY KEY,
        username TEXT,
        first_seen TEXT,
        last_seen TEXT
    )""")
    c.execute("""CREATE TABLE IF NOT EXISTS sales (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id INTEGER,
        username TEXT,
        product TEXT,
        price INTEGER,
        mode TEXT,
        date TEXT
    )""")
    c.execute("""CREATE TABLE IF NOT EXISTS feedback (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id INTEGER,
        username TEXT,
        type TEXT,
        message TEXT,
        date TEXT
    )""")
    c.execute("""CREATE TABLE IF NOT EXISTS admin_generations (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        product TEXT,
        data TEXT,
        mode TEXT,
        date TEXT
    )""")
    c.execute("""CREATE TABLE IF NOT EXISTS portfolio (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id INTEGER,
        bot_name TEXT,
        bot_type TEXT,
        bot_link TEXT,
        date TEXT
    )""")
    conn.commit()
    conn.close()

def add_user(user_id, username):
    conn = sqlite3.connect(DB_FILE)
    c = conn.cursor()
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    c.execute("INSERT OR IGNORE INTO users VALUES (?, ?, ?, ?)", (user_id, username, now, now))
    c.execute("UPDATE users SET last_seen = ?, username = ? WHERE user_id = ?", (now, username, user_id))
    conn.commit()
    conn.close()

def add_sale(user_id, username, product, price, mode):
    conn = sqlite3.connect(DB_FILE)
    c = conn.cursor()
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    c.execute("INSERT INTO sales (user_id, username, product, price, mode, date) VALUES (?, ?, ?, ?, ?, ?)",
              (user_id, username, product, price, mode, now))
    conn.commit()
    conn.close()

def add_feedback(user_id, username, fb_type, message):
    conn = sqlite3.connect(DB_FILE)
    c = conn.cursor()
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    c.execute("INSERT INTO feedback (user_id, username, type, message, date) VALUES (?, ?, ?, ?, ?)",
              (user_id, username, fb_type, message, now))
    conn.commit()
    conn.close()

def add_admin_gen(product, data, mode):
    conn = sqlite3.connect(DB_FILE)
    c = conn.cursor()
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    c.execute("INSERT INTO admin_generations (product, data, mode, date) VALUES (?, ?, ?, ?)",
              (product, str(data), mode, now))
    conn.commit()
    conn.close()

def add_portfolio(user_id, bot_name, bot_type, bot_link):
    conn = sqlite3.connect(DB_FILE)
    c = conn.cursor()
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    c.execute("INSERT INTO portfolio (user_id, bot_name, bot_type, bot_link, date) VALUES (?, ?, ?, ?, ?)",
              (user_id, bot_name, bot_type, bot_link, now))
    conn.commit()
    conn.close()

def get_stats():
    conn = sqlite3.connect(DB_FILE)
    c = conn.cursor()
    c.execute("SELECT COUNT(*) FROM users")
    users = c.fetchone()[0]
    c.execute("SELECT COUNT(*) FROM sales")
    sales = c.fetchone()[0]
    c.execute("SELECT SUM(price) FROM sales")
    total = c.fetchone()[0] or 0
    c.execute("SELECT product, COUNT(*) FROM sales GROUP BY product ORDER BY COUNT(*) DESC")
    top_products = c.fetchall()
    c.execute("SELECT * FROM sales ORDER BY id DESC LIMIT 5")
    last_sales = c.fetchall()
    c.execute("SELECT COUNT(*) FROM admin_generations")
    admin_gens = c.fetchone()[0]
    c.execute("SELECT COUNT(*) FROM portfolio")
    portfolio_count = c.fetchone()[0]
    conn.close()
    return users, sales, total, top_products, last_sales, admin_gens, portfolio_count

# === ЗАГРУЗКА МОДЕЛЕЙ ===
def fetch_free_models():
    try:
        resp = requests.get("https://openrouter.ai/api/v1/models", timeout=15)
        if resp.status_code != 200:
            logger.warning(f"OpenRouter models endpoint returned {resp.status_code}")
            return []
        data = resp.json().get("data", [])
        free_models = []
        for model in data:
            model_id = model.get("id", "")
            if ":free" in model_id or (
                model.get("pricing", {}).get("promo") == "0"
                and model.get("pricing", {}).get("completion") == "0"
            ):
                free_models.append(model_id)
        priority = [m for m in DEFAULT_MODELS if m in free_models]
        others = [m for m in free_models if m not in priority]
        logger.info(f"Fetched {len(free_models)} free models from OpenRouter")
        return priority + others
    except Exception as e:
        logger.warning(f"Failed to fetch OpenRouter models: {e}")
        return []

def load_model_list():
    # Refresh cache if older than 24 hours or missing
    if os.path.exists(MODEL_LIST_FILE):
        try:
            age = datetime.now() - datetime.fromtimestamp(os.path.getmtime(MODEL_LIST_FILE))
            if age.total_seconds() < 86400:
                with open(MODEL_LIST_FILE, "r") as f:
                    data = json.load(f)
                    models = data.get("models", [])
                    if models:
                        logger.info(f"Using cached models ({len(models)} models, age {age.days}d)")
                        return models
            else:
                logger.info("Model cache expired, refreshing...")
        except Exception as e:
            logger.warning(f"Error reading model cache: {e}")
    models = fetch_free_models()
    if models:
        try:
            with open(MODEL_LIST_FILE, "w") as f:
                json.dump({"updated": str(datetime.now()), "count": len(models), "models": models}, f)
        except Exception as e:
            logger.warning(f"Could not write model cache: {e}")
        return models
    logger.warning(f"Using fallback DEFAULT_MODELS ({len(DEFAULT_MODELS)} models)")
    return DEFAULT_MODELS

WORKING_MODELS = load_model_list()
CURRENT_MODEL_INDEX = 0

def get_next_model():
    global CURRENT_MODEL_INDEX
    if CURRENT_MODEL_INDEX < len(WORKING_MODELS):
        model = WORKING_MODELS[CURRENT_MODEL_INDEX]
        CURRENT_MODEL_INDEX += 1
        return model
    return None

def reset_model_index():
    global CURRENT_MODEL_INDEX
    CURRENT_MODEL_INDEX = 0

bot = Bot(token=TOKEN)
storage = MemoryStorage()
dp = Dispatcher(storage=storage)

PRODUCTS = {
    "bot_visitor": {
        "name": "🤖 Бот-Визитка",
        "desc": "Красивая визитка: услуги, контакты, отзывы. Для фрилансеров и бизнеса.",
        "price": 599,
        "prompt": "Напиши код Telegram бота на aiogram 3.x. Бот-визитка. Имя: {name}. Услуги: {about}. Контакт: @{contact}. При /start выводит инфу и 3 инлайн-кнопки: Связаться (url t.me/{contact}), Портфолио (url t.me/{contact}), Отзывы (callback_data=reviews). ТОЛЬКО ЧИСТЫЙ КОД PYTHON БЕЗ ПОЯСНЕНИЙ. Токен из config.ini."
    },
    "bot_quiz": {
        "name": "📋 Бот-Квиз",
        "desc": "Опросник на 5 вопросов с сохранением ответов.",
        "price": 999,
        "prompt": "Напиши код Telegram бота на aiogram 3.x. Опросник: {quiz_title}. 5 вопросов через FSM. ТОЛЬКО ЧИСТЫЙ КОД PYTHON БЕЗ ПОЯСНЕНИЙ. Токен из config.ini."
    },
    "bot_notify": {
        "name": "🔔 Бот-Рассылка",
        "desc": "Сбор подписчиков + админская рассылка.",
        "price": 1499,
        "prompt": "Напиши код Telegram бота на aiogram 3.x. Рассылка: {channel_name}. /start добавляет юзера в SQLite. /send только для ADMIN_ID. ТОЛЬКО ЧИСТЫЙ КОД PYTHON БЕЗ ПОЯСНЕНИЙ. Токен и ADMIN_ID из config.ini."
    },
    "bot_shop": {
        "name": "🛒 Мини-Магазин",
        "desc": "Каталог товаров, заявки админу. Для продаж в Telegram.",
        "price": 1999,
        "prompt": "Напиши код Telegram бота на aiogram 3.x. Магазин: {shop_name}. 3 товара с ценами. Инлайн-кнопки. Заявка пересылается ADMIN_ID. ТОЛЬКО ЧИСТЫЙ КОД PYTHON БЕЗ ПОЯСНЕНИЙ. Токен и ADMIN_ID из config.ini."
    }
}

_TEMPLATE_VISITOR = '''import asyncio, logging
from aiogram import Bot, Dispatcher, types
from aiogram.filters import Command
from configparser import ConfigParser

logging.basicConfig(level=logging.INFO)
config = ConfigParser()
config.read("config.ini")
bot = Bot(token=config.get("BOT", "TOKEN"))
dp = Dispatcher()

NAME = "[[NAME]]"
ABOUT = "[[ABOUT]]"
CONTACT = "[[CONTACT]]"

@dp.message(Command("start"))
async def cmd_start(m: types.Message):
    text = f"👤 {NAME}\\n\\n📝 {ABOUT}"
    kb = types.InlineKeyboardMarkup(inline_keyboard=[
        [types.InlineKeyboardButton(text="📞 Связаться", url=f"https://t.me/{CONTACT}")],
        [types.InlineKeyboardButton(text="💼 Портфолио", url=f"https://t.me/{CONTACT}")],
        [types.InlineKeyboardButton(text="⭐ Отзывы", callback_data="reviews")],
    ])
    await m.answer(text, reply_markup=kb)

@dp.callback_query(F.data == "reviews")
async def show_reviews(c: types.CallbackQuery):
    await c.message.answer(f"⭐ Отзывы: @{CONTACT}")
    await c.answer()

async def main():
    await dp.start_polling(bot)

if __name__ == "__main__":
    asyncio.run(main())
'''

_TEMPLATE_QUIZ = '''import asyncio, logging
from aiogram import Bot, Dispatcher, types, F
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.storage.memory import MemoryStorage
from configparser import ConfigParser

logging.basicConfig(level=logging.INFO)
config = ConfigParser()
config.read("config.ini")
bot = Bot(token=config.get("BOT", "TOKEN"))
dp = Dispatcher(storage=MemoryStorage())

QUIZ_TITLE = "[[QUIZ_TITLE]]"

class QuizStates(StatesGroup):
    q1 = State()
    q2 = State()
    q3 = State()
    q4 = State()
    q5 = State()

QUESTIONS = [
    "Вопрос 1: Как вас зовут?",
    "Вопрос 2: Сколько вам лет?",
    "Вопрос 3: Ваш город?",
    "Вопрос 4: Чем занимаетесь?",
    "Вопрос 5: Ваше хобби?",
]

@dp.message(Command("start"))
async def cmd_start(m: types.Message, state: FSMContext):
    await m.answer(f"📋 {QUIZ_TITLE}\\n\\n{QUESTIONS[0]}")
    await state.set_state(QuizStates.q1)

@dp.message(QuizStates.q1)
async def answer_q1(m: types.Message, state: FSMContext):
    await state.update_data(a1=m.text)
    await m.answer(QUESTIONS[1])
    await state.set_state(QuizStates.q2)

@dp.message(QuizStates.q2)
async def answer_q2(m: types.Message, state: FSMContext):
    await state.update_data(a2=m.text)
    await m.answer(QUESTIONS[2])
    await state.set_state(QuizStates.q3)

@dp.message(QuizStates.q3)
async def answer_q3(m: types.Message, state: FSMContext):
    await state.update_data(a3=m.text)
    await m.answer(QUESTIONS[3])
    await state.set_state(QuizStates.q4)

@dp.message(QuizStates.q4)
async def answer_q4(m: types.Message, state: FSMContext):
    await state.update_data(a4=m.text)
    await m.answer(QUESTIONS[4])
    await state.set_state(QuizStates.q5)

@dp.message(QuizStates.q5)
async def answer_q5(m: types.Message, state: FSMContext):
    await state.update_data(a5=m.text)
    data = await state.get_data()
    result = (
        f"✅ Спасибо!\\n\\nВаши ответы:\\n"
        f"1. {data.get('a1', '-')}\\n"
        f"2. {data.get('a2', '-')}\\n"
        f"3. {data.get('a3', '-')}\\n"
        f"4. {data.get('a4', '-')}\\n"
        f"5. {data.get('a5', '-')}"
    )
    await m.answer(result)
    await state.clear()

async def main():
    await dp.start_polling(bot)

if __name__ == "__main__":
    asyncio.run(main())
'''

_TEMPLATE_NOTIFY = '''import asyncio, logging, sqlite3
from aiogram import Bot, Dispatcher, types
from aiogram.filters import Command
from configparser import ConfigParser

logging.basicConfig(level=logging.INFO)
config = ConfigParser()
config.read("config.ini")
TOKEN = config.get("BOT", "TOKEN")
ADMIN_ID = int(config.get("BOT", "ADMIN_ID", fallback="0"))

CHANNEL_NAME = "[[CHANNEL_NAME]]"

bot = Bot(token=TOKEN)
dp = Dispatcher()

def init_db():
    conn = sqlite3.connect("subs.db")
    conn.execute("CREATE TABLE IF NOT EXISTS subscribers (id INTEGER PRIMARY KEY)")
    conn.commit()
    conn.close()

def add_subscriber(user_id):
    conn = sqlite3.connect("subs.db")
    conn.execute("INSERT OR IGNORE INTO subscribers (id) VALUES (?)", (user_id,))
    conn.commit()
    conn.close()

def get_all_subscribers():
    conn = sqlite3.connect("subs.db")
    rows = conn.execute("SELECT id FROM subscribers").fetchall()
    conn.close()
    return [r[0] for r in rows]

@dp.message(Command("start"))
async def cmd_start(m: types.Message):
    add_subscriber(m.from_user.id)
    await m.answer(f"🔔 Вы подписаны на рассылку: {CHANNEL_NAME}")

@dp.message(Command("send"))
async def cmd_send(m: types.Message):
    if m.from_user.id != ADMIN_ID:
        return
    text = m.text.replace("/send", "").strip()
    if not text:
        await m.answer("Использование: /send Ваш текст")
        return
    count = 0
    for uid in get_all_subscribers():
        try:
            await bot.send_message(uid, text)
            count += 1
        except Exception:
            pass
    await m.answer(f"✅ Отправлено: {count}")

async def main():
    init_db()
    await dp.start_polling(bot)

if __name__ == "__main__":
    asyncio.run(main())
'''

_TEMPLATE_SHOP = '''import asyncio, logging
from aiogram import Bot, Dispatcher, types, F
from aiogram.filters import Command
from configparser import ConfigParser

logging.basicConfig(level=logging.INFO)
config = ConfigParser()
config.read("config.ini")
TOKEN = config.get("BOT", "TOKEN")
ADMIN_ID = int(config.get("BOT", "ADMIN_ID", fallback="0"))

SHOP_NAME = "[[SHOP_NAME]]"
CONTACT = "[[CONTACT]]"

PRODUCTS = {
    "Товар 1": "1000 руб",
    "Товар 2": "2000 руб",
    "Товар 3": "3000 руб",
}

bot = Bot(token=TOKEN)
dp = Dispatcher()

@dp.message(Command("start"))
async def cmd_start(m: types.Message):
    text = f"🛒 {SHOP_NAME}\\n\\nВыберите товар:"
    buttons = [
        [types.InlineKeyboardButton(text=f"{name} - {price}", callback_data=f"buy_{name}")]
        for name, price in PRODUCTS.items()
    ]
    buttons.append([types.InlineKeyboardButton(text="📞 Контакты", url=f"https://t.me/{CONTACT}")])
    kb = types.InlineKeyboardMarkup(inline_keyboard=buttons)
    await m.answer(text, reply_markup=kb)

@dp.callback_query(F.data.startswith("buy_"))
async def buy_item(c: types.CallbackQuery):
    item = c.data.replace("buy_", "")
    price = PRODUCTS.get(item, "?")
    await c.message.answer(f"✅ Вы выбрали: {item} за {price}\\nАдмин свяжется с вами.")
    username = c.from_user.username or c.from_user.id
    await bot.send_message(ADMIN_ID, f"🛒 Новый заказ: {item} - {price}\\nОт: @{username}")
    await c.answer()

async def main():
    await dp.start_polling(bot)

if __name__ == "__main__":
    asyncio.run(main())
'''

def _escape_for_python_string(value):
    return (str(value)
            .replace("\\", "\\\\")
            .replace('"', '\\"')
            .replace("\n", "\\n")
            .replace("\r", "\\r")
            .replace("\t", "\\t"))

def _render_template(template_str, data):
    result = template_str
    replacements = {
        "[[NAME]]": _escape_for_python_string(data.get("name", "Имя")),
        "[[ABOUT]]": _escape_for_python_string(data.get("about", "Услуги")),
        "[[CONTACT]]": _escape_for_python_string(data.get("contact_username", "username")),
        "[[QUIZ_TITLE]]": _escape_for_python_string(data.get("quiz_title", "Опрос")),
        "[[CHANNEL_NAME]]": _escape_for_python_string(data.get("channel_name", "Рассылка")),
        "[[SHOP_NAME]]": _escape_for_python_string(data.get("shop_name", "Магазин")),
    }
    for placeholder, value in replacements.items():
        result = result.replace(placeholder, value)
    return result

HARDCODED_TEMPLATES = {
    "bot_visitor": lambda d: _render_template(_TEMPLATE_VISITOR, d),
    "bot_quiz": lambda d: _render_template(_TEMPLATE_QUIZ, d),
    "bot_notify": lambda d: _render_template(_TEMPLATE_NOTIFY, d),
    "bot_shop": lambda d: _render_template(_TEMPLATE_SHOP, d),
}

class OrderState(StatesGroup):
    entering_name = State()
    entering_about = State()
    entering_contact = State()
    entering_quiz_title = State()
    entering_channel_name = State()
    entering_shop_name = State()
    confirming = State()

class FeedbackState(StatesGroup):
    waiting_review = State()
    waiting_complaint = State()
    waiting_idea = State()

class PortfolioState(StatesGroup):
    waiting_bot_name = State()
    waiting_bot_type = State()
    waiting_bot_link = State()

# === ГЕНЕРАЦИЯ С ЗАПАСНЫМИ ИИ ===

def _validate_python_code(code):
    try:
        compile(code, "<generated>", "exec")
        return True
    except SyntaxError:
        return False

def _clean_ai_code(raw):
    code = raw.strip()
    code = re.sub(r'^```(?:python)?\s*\n?', '', code)
    code = re.sub(r'\n?```\s*$', '', code)
    return code

def _validate_config_access(code):
    """Check that config section names in code match [BOT] (uppercase) written by build_zip."""
    # Find all config["..."] or config.get("...") accesses
    section_refs = re.findall(r'config\[["\']([^"\']+)["\']\]', code)
    section_refs += re.findall(r'config\.get\(["\']([^"\']+)["\']', code)
    for section in section_refs:
        if section != "BOT":
            logger.warning(f"Config section '{section}' doesn't match '[BOT]' — will KeyError")
            return False
    # Also check TOKEN access pattern
    if 'config' in code and 'TOKEN' in code.upper():
        # If code reads token, section must be BOT
        if re.search(r'config\[["\'][a-z]', code):
            logger.warning("Lowercase config section detected — KeyError at runtime")
            return False
    return True

def _validate_bot_features(code, pid):
    """Check that generated code has required features for the bot type."""
    checks = {
        "bot_quiz": ["FSMContext", "StatesGroup", "set_state"],
        "bot_shop": ["PRODUCTS", "callback_data", "InlineKeyboardButton"],
        "bot_notify": ["sqlite3", "ADMIN_ID", "send_message"],
        "bot_visitor": ["InlineKeyboardMarkup", "InlineKeyboardButton", "t.me"],
    }
    required = checks.get(pid, [])
    for feature in required:
        if feature not in code:
            logger.warning(f"Bot type '{pid}' missing required feature: {feature}")
            return False
    return True

def _validate_generated_bot(code, pid):
    """Comprehensive validation: syntax + config + features."""
    if not _validate_python_code(code):
        logger.warning("Syntax error in generated code")
        return False
    if not _validate_config_access(code):
        return False
    if not _validate_bot_features(code, pid):
        return False
    return True

async def try_openrouter(prompt, pid):
    if not OPENROUTER_KEY:
        return None, None
    reset_model_index()
    while True:
        model = get_next_model()
        if model is None:
            break
        try:
            client = AsyncOpenAI(base_url="https://openrouter.ai/api/v1", api_key=OPENROUTER_KEY, timeout=30)
            response = await client.chat.completions.create(
                model=model,
                messages=[{"role": "system", "content": "Ты senior Python разработчик. Отвечай ТОЛЬКО чистым кодом. Используй config['BOT']['TOKEN'] для чтения токена."},
                          {"role": "user", "content": prompt}],
                temperature=0.2, max_tokens=2500
            )
            code = _clean_ai_code(response.choices[0].message.content)
            if 'import' in code and 'def ' in code and _validate_generated_bot(code, pid):
                return code, f"✅ ИИ: {model}"
            logger.warning(f"OpenRouter model {model} returned invalid code")
        except Exception as e:
            logger.warning(f"OpenRouter model {model} failed: {e}")
            continue
    return None, None

async def try_mistral(prompt, pid):
    if not MISTRAL_KEY:
        return None, None
    try:
        client = AsyncOpenAI(base_url="https://api.mistral.ai/v1", api_key=MISTRAL_KEY, timeout=30)
        response = await client.chat.completions.create(
            model="mistral-small-latest",
            messages=[{"role": "system", "content": "Ты senior Python разработчик. Отвечай ТОЛЬКО чистым кодом. Используй config['BOT']['TOKEN'] для чтения токена."},
                      {"role": "user", "content": prompt}],
            temperature=0.2, max_tokens=2500
        )
        code = _clean_ai_code(response.choices[0].message.content)
        if 'import' in code and 'def ' in code and _validate_generated_bot(code, pid):
            return code, "✅ ИИ: Mistral"
        logger.warning("Mistral returned invalid code")
    except Exception as e:
        logger.warning(f"Mistral failed: {e}")
    return None, None

async def try_deepseek(prompt, pid):
    if not DEEPSEEK_KEY:
        return None, None
    try:
        client = AsyncOpenAI(base_url="https://api.deepseek.com/v1", api_key=DEEPSEEK_KEY, timeout=30)
        response = await client.chat.completions.create(
            model="deepseek-chat",
            messages=[{"role": "system", "content": "Ты senior Python разработчик. Отвечай ТОЛЬКО чистым кодом. Используй config['BOT']['TOKEN'] для чтения токена."},
                      {"role": "user", "content": prompt}],
            temperature=0.2, max_tokens=2500
        )
        code = _clean_ai_code(response.choices[0].message.content)
        if 'import' in code and 'def ' in code and _validate_generated_bot(code, pid):
            return code, "✅ ИИ: DeepSeek"
        logger.warning("DeepSeek returned invalid code")
    except Exception as e:
        logger.warning(f"DeepSeek failed: {e}")
    return None, None

async def try_qwen(prompt, pid):
    if not QWEN_KEY:
        return None, None
    try:
        client = AsyncOpenAI(base_url="https://dashscope.aliyuncs.com/compatible-mode/v1", api_key=QWEN_KEY, timeout=30)
        response = await client.chat.completions.create(
            model="qwen-turbo",
            messages=[{"role": "system", "content": "Ты senior Python разработчик. Отвечай ТОЛЬКО чистым кодом. Используй config['BOT']['TOKEN'] для чтения токена."},
                      {"role": "user", "content": prompt}],
            temperature=0.2, max_tokens=2500
        )
        code = _clean_ai_code(response.choices[0].message.content)
        if 'import' in code and 'def ' in code and _validate_generated_bot(code, pid):
            return code, "✅ ИИ: Qwen"
        logger.warning("Qwen returned invalid code")
    except Exception as e:
        logger.warning(f"Qwen failed: {e}")
    return None, None

async def generate_with_ai(prompt, pid):
    result = await try_openrouter(prompt, pid)
    if result and result[0]:
        return result
    result = await try_mistral(prompt, pid)
    if result and result[0]:
        return result
    result = await try_deepseek(prompt, pid)
    if result and result[0]:
        return result
    result = await try_qwen(prompt, pid)
    if result and result[0]:
        return result
    return None, "❌ Все ИИ не ответили. Использую шаблон."

def build_zip(code):
    buffer = io.BytesIO()
    readme = f"""🤖 ИНСТРУКЦИЯ ПО ЗАПУСКУ БОТА
{'=' * 40}

📦 СОСТАВ АРХИВА:
• bot.py — код бота (aiogram 3.x)
• config.ini — настройки (токен, admin_id)
• requirements.txt — зависимости
• README.md — эта инструкция

🚀 ЗАПУСК ЗА 5 МИНУТ:

1️⃣ Создай бота в @BotFather
   • Открой @BotFather в Telegram
   • Отправь /newbot
   • Придумай имя и username
   • Скопируй токен ( Looks like 123456:ABC-DEF )

2️⃣ Установи Python 3.8+
   • Windows: python.org
   • macOS: brew install python
   • Ubuntu: sudo apt install python3

3️⃣ Распакуй архив и открой терминал в папке

4️⃣ Установи зависимости:
   pip install -r requirements.txt

5️⃣ Открой config.ini и замени:
   TOKEN = вставь_свой_токен
   ADMIN_ID = ваш_telegram_id (можно узнать через @userinfobot)

6️⃣ Запусти:
   python bot.py

❄️ Для hosting (render.com, pythonanywhere):
   • Создай Web Service
   • Build: pip install -r requirements.txt
   • Start: python bot.py
   • Added config.ini как Environment Variable или файл

💬 Поддержка: @{SELLER_USERNAME}
"""
    with zipfile.ZipFile(buffer, 'w', zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("bot.py", code)
        zf.writestr("config.ini", "[BOT]\nTOKEN = YOUR_BOT_TOKEN_HERE\nADMIN_ID = YOUR_TELEGRAM_ID_HERE\n")
        zf.writestr("requirements.txt", "aiogram>=3.2.0\n")
        zf.writestr("README.md", readme)
    buffer.seek(0)
    return buffer.getvalue()

# === ОБРАБОТЧИКИ ===

@dp.message(Command("start"))
async def start(m: Message):
    add_user(m.from_user.id, m.from_user.username or "unknown")
    
    welcome_text = (
        "🤖 BOT FACTORY v9.0\n"
        "—————————————————\n"
        "🚀 Создаю Telegram-ботов под ключ\n\n"
        "📌 Каталог:\n"
        "• Визитка — 599⭐\n"
        "• Квиз — 999⭐\n"
        "• Рассылка — 1499⭐\n"
        "• Магазин — 1999⭐\n\n"
        "🧠 Технология:\n"
        "OpenRouter → Mistral → DeepSeek → Qwen\n"
        "Если ИИ упал — шаблон.\n\n"
        "👇 Выберите действие:"
    )
    
    if m.from_user.id == ADMIN_ID:
        kb = types.InlineKeyboardMarkup(inline_keyboard=[
            [types.InlineKeyboardButton(text="👑 АДМИН-ПАНЕЛЬ", callback_data="admin_panel")],
            [types.InlineKeyboardButton(text="🆓 БЕСПЛАТНАЯ ГЕНЕРАЦИЯ", callback_data="admin_free_gen")],
            [types.InlineKeyboardButton(text="🛍 Каталог", callback_data="catalog")],
            [types.InlineKeyboardButton(text="📖 Что я получу?", callback_data="whatiget")],
            [types.InlineKeyboardButton(text="📂 Портфолио", callback_data="portfolio_menu")],
            [types.InlineKeyboardButton(text="💬 Поддержка", url=f"https://t.me/{SELLER_USERNAME}")]
        ])
    else:
        kb = types.InlineKeyboardMarkup(inline_keyboard=[
            [types.InlineKeyboardButton(text="🚀 НАЧАТЬ", callback_data="catalog")],
            [types.InlineKeyboardButton(text="🛍 Каталог", callback_data="catalog")],
            [types.InlineKeyboardButton(text="📖 Что я получу?", callback_data="whatiget")],
            [types.InlineKeyboardButton(text="📂 Портфолио", callback_data="view_portfolio")],
            [types.InlineKeyboardButton(text="⭐ Отзыв", callback_data="leave_review")],
            [types.InlineKeyboardButton(text="😢 Жалоба", callback_data="leave_complaint")],
            [types.InlineKeyboardButton(text="💡 Идея", callback_data="leave_idea")],
            [types.InlineKeyboardButton(text="💬 Поддержка", url=f"https://t.me/{SELLER_USERNAME}")]
        ])
    
    await m.answer(welcome_text, reply_markup=kb)

# === АДМИН-ПАНЕЛЬ ===

@dp.callback_query(F.data == "admin_panel")
async def admin_panel(c: CallbackQuery):
    if c.from_user.id != ADMIN_ID:
        await c.answer("🔒 Только для создателя")
        return
    users, sales, total, top_products, last_sales, admin_gens, portfolio_count = get_stats()
    text = (
        f"👑 АДМИН-ПАНЕЛЬ\n"
        f"—————————————————\n"
        f"👥 Пользователей: {users}\n"
        f"💰 Продаж: {sales}\n"
        f"💵 Выручка: {total} ⭐\n"
        f"🆓 Генераций: {admin_gens}\n"
        f"📂 Портфолио: {portfolio_count}\n"
    )
    kb = types.InlineKeyboardMarkup(inline_keyboard=[
        [types.InlineKeyboardButton(text="📊 Статистика", callback_data="stats")],
        [types.InlineKeyboardButton(text="💰 Продажи", callback_data="sales_history")],
        [types.InlineKeyboardButton(text="🧠 Тест ИИ", callback_data="test_ai")],
        [types.InlineKeyboardButton(text="🔄 Обновить модели", callback_data="refresh_models")],
        [types.InlineKeyboardButton(text="➕ Портфолио", callback_data="add_portfolio")],
        [types.InlineKeyboardButton(text="🆓 Генерация", callback_data="admin_free_gen")],
        [types.InlineKeyboardButton(text="🔙 Назад", callback_data="back_to_start")],
    ])
    await c.message.answer(text, reply_markup=kb)
    await c.answer()

@dp.callback_query(F.data == "stats")
async def stats(c: CallbackQuery):
    if c.from_user.id != ADMIN_ID:
        await c.answer("🔒 Только для создателя")
        return
    users, sales, total, top_products, last_sales, admin_gens, portfolio_count = get_stats()
    text = f"📊 Статистика\n\n👥 Пользователей: {users}\n💰 Продаж: {sales}\n💵 Выручка: {total} ⭐\n🆓 Генераций: {admin_gens}\n📂 Портфолио: {portfolio_count}"
    await c.message.answer(text)
    await c.answer()

@dp.callback_query(F.data == "sales_history")
async def sales_history(c: CallbackQuery):
    if c.from_user.id != ADMIN_ID:
        await c.answer("🔒 Только для создателя")
        return
    conn = sqlite3.connect(DB_FILE)
    cur = conn.cursor()
    cur.execute("SELECT * FROM sales ORDER BY id DESC LIMIT 20")
    rows = cur.fetchall()
    conn.close()
    if not rows:
        await c.message.answer("Продаж пока нет.")
    else:
        text = "Продажи:\n\n"
        total_sum = 0
        for s in rows:
            text += f"• {s[2]} — {s[3]} ({s[4]}⭐)\n"
            total_sum += s[4]
        text += f"\n💵 Итого: {total_sum} ⭐"
        await c.message.answer(text)
    await c.answer()

@dp.callback_query(F.data == "test_ai")
async def test_ai(c: CallbackQuery):
    if c.from_user.id != ADMIN_ID:
        await c.answer("🔒 Только для создателя")
        return
    await c.message.answer("🧠 Диагностика ИИ...")
    
    diag = []
    diag.append(f"OpenRouter key: {'✅ установлен' if OPENROUTER_KEY and 'your_' not in OPENROUTER_KEY else '❌ не задан или плейсхолдер'}")
    diag.append(f"Mistral key: {'✅ установлен' if MISTRAL_KEY and 'your_' not in MISTRAL_KEY else '❌ не задан'}")
    diag.append(f"DeepSeek key: {'✅ установлен' if DEEPSEEK_KEY and 'your_' not in DEEPSEEK_KEY else '❌ не задан'}")
    diag.append(f"Qwen key: {'✅ установлен' if QWEN_KEY and 'your_' not in QWEN_KEY else '❌ не задан'}")
    diag.append(f"Models loaded: {len(WORKING_MODELS)}")
    diag.append(f"First model: {WORKING_MODELS[0] if WORKING_MODELS else 'нет'}")
    
    await c.message.answer("📋 Диагностика:\n" + "\n".join(diag))
    
    prompt = "Напиши код Telegram бота на aiogram 3.x. Простая визитка. Имя: Тест. ТОЛЬКО КОД."
    code, mode = await generate_with_ai(prompt, "bot_visitor")
    if code:
        await c.message.answer(f"✅ Готово! Режим: {mode}")
    else:
        await c.message.answer(f"❌ {mode}\n\nПроверь логи сервера для деталей.")
    await c.answer()

@dp.callback_query(F.data == "view_feedback")
async def view_feedback(c: CallbackQuery):
    if c.from_user.id != ADMIN_ID:
        await c.answer("🔒 Только для создателя")
        return
    conn = sqlite3.connect(DB_FILE)
    cur = conn.cursor()
    cur.execute("SELECT * FROM feedback ORDER BY id DESC LIMIT 20")
    rows = cur.fetchall()
    conn.close()
    if not rows:
        await c.message.answer("Отзывов нет.")
    else:
        text = "Отзывы:\n\n"
        for r in rows:
            text += f"[{r[3]}] {r[4][:50]}\n"
        await c.message.answer(text)
    await c.answer()

@dp.callback_query(F.data == "refresh_models")
async def refresh_models(c: CallbackQuery):
    if c.from_user.id != ADMIN_ID:
        await c.answer("🔒 Только для создателя")
        return
    global WORKING_MODELS
    new_models = fetch_free_models()
    if new_models:
        WORKING_MODELS = new_models
        await c.message.answer(f"✅ Моделей: {len(new_models)}")
    else:
        await c.message.answer("❌ Не удалось")
    await c.answer()

@dp.callback_query(F.data == "back_to_start")
async def back_to_start(c: CallbackQuery):
    await start(c.message)
    await c.answer()

# === ПОРТФОЛИО ===

@dp.callback_query(F.data == "portfolio_menu")
async def portfolio_menu(c: CallbackQuery):
    if c.from_user.id != ADMIN_ID:
        await c.answer("🔒 Только для создателя")
        return
    kb = types.InlineKeyboardMarkup(inline_keyboard=[
        [types.InlineKeyboardButton(text="➕ Добавить", callback_data="add_portfolio")],
        [types.InlineKeyboardButton(text="👀 Смотреть", callback_data="view_portfolio")],
        [types.InlineKeyboardButton(text="🔙 Назад", callback_data="admin_panel")],
    ])
    await c.message.answer("📂 Портфолио:", reply_markup=kb)
    await c.answer()

@dp.callback_query(F.data == "add_portfolio")
async def add_portfolio(c: CallbackQuery, state: FSMContext):
    if c.from_user.id != ADMIN_ID:
        await c.answer("🔒 Только для создателя")
        return
    await c.message.answer("Введи название бота:")
    await state.set_state(PortfolioState.waiting_bot_name)
    await c.answer()

@dp.message(PortfolioState.waiting_bot_name)
async def get_bot_name(m: Message, state: FSMContext):
    await state.update_data(bot_name=m.text)
    await m.answer("Тип бота:")
    await state.set_state(PortfolioState.waiting_bot_type)

@dp.message(PortfolioState.waiting_bot_type)
async def get_bot_type(m: Message, state: FSMContext):
    await state.update_data(bot_type=m.text)
    await m.answer("Ссылка (например @bot):")
    await state.set_state(PortfolioState.waiting_bot_link)

@dp.message(PortfolioState.waiting_bot_link)
async def get_bot_link(m: Message, state: FSMContext):
    data = await state.get_data()
    add_portfolio(m.from_user.id, data['bot_name'], data['bot_type'], m.text)
    await m.answer("✅ Добавлено!")
    await state.clear()

@dp.callback_query(F.data == "view_portfolio")
async def view_portfolio(c: CallbackQuery):
    conn = sqlite3.connect(DB_FILE)
    cur = conn.cursor()
    cur.execute("SELECT * FROM portfolio ORDER BY id DESC LIMIT 10")
    rows = cur.fetchall()
    conn.close()
    if not rows:
        await c.message.answer("Портфолио пусто.")
    else:
        text = "Портфолио:\n\n"
        for r in rows:
            text += f"• {r[2]} ({r[3]}) — {r[4]}\n"
        await c.message.answer(text)
    await c.answer()

# === БЕСПЛАТНАЯ ГЕНЕРАЦИЯ ===

@dp.callback_query(F.data == "admin_free_gen")
async def admin_free_gen(c: CallbackQuery):
    if c.from_user.id != ADMIN_ID:
        await c.answer("🔒 Только для создателя")
        return
    kb = types.InlineKeyboardMarkup(inline_keyboard=[
        [types.InlineKeyboardButton(text="🤖 Визитка", callback_data="genfree_bot_visitor")],
        [types.InlineKeyboardButton(text="📋 Квиз", callback_data="genfree_bot_quiz")],
        [types.InlineKeyboardButton(text="🔔 Рассылка", callback_data="genfree_bot_notify")],
        [types.InlineKeyboardButton(text="🛒 Магазин", callback_data="genfree_bot_shop")],
        [types.InlineKeyboardButton(text="🔙 Назад", callback_data="admin_panel")],
    ])
    await c.message.answer("🆓 Бесплатная генерация:", reply_markup=kb)
    await c.answer()

@dp.callback_query(F.data.startswith("genfree_"))
async def genfree_select(c: CallbackQuery, state: FSMContext):
    if c.from_user.id != ADMIN_ID:
        await c.answer("🔒 Только для создателя")
        return
    pid = c.data.replace("genfree_", "")
    if pid not in PRODUCTS:
        await c.answer("Ошибка")
        return
    await state.update_data(product_id=pid, free_mode=True)
    if pid == "bot_visitor":
        await c.message.answer("Имя / название:")
        await state.set_state(OrderState.entering_name)
    elif pid == "bot_quiz":
        await c.message.answer("Тема квиза:")
        await state.set_state(OrderState.entering_quiz_title)
    elif pid == "bot_notify":
        await c.message.answer("Название рассылки:")
        await state.set_state(OrderState.entering_channel_name)
    elif pid == "bot_shop":
        await c.message.answer("Название магазина:")
        await state.set_state(OrderState.entering_shop_name)
    await c.answer()

@dp.message(OrderState.entering_shop_name)
async def get_shop_name(m: Message, state: FSMContext):
    await state.update_data(shop_name=m.text)
    await m.answer("Контакт (без @):")
    await state.set_state(OrderState.entering_contact)

# === КАТАЛОГ ===

@dp.callback_query(F.data == "catalog")
async def catalog(c: CallbackQuery):
    for pid, p in PRODUCTS.items():
        kb = types.InlineKeyboardMarkup(inline_keyboard=[
            [types.InlineKeyboardButton(text=f"🎯 Выбрать ({p['price']}⭐)", callback_data=f"select_{pid}")]
        ])
        await c.message.answer(f"{p['name']}\n{p['desc']}\nЦена: {p['price']}⭐", reply_markup=kb)
    await c.answer()

@dp.callback_query(F.data == "howto")
async def howto(c: CallbackQuery):
    await c.message.answer("1️⃣ Выберите бота\n2️⃣ Введите данные\n3️⃣ Оплатите звёздами\n4️⃣ Получите ZIP\n5️⃣ Запустите")
    await c.answer()

@dp.callback_query(F.data == "whatiget")
async def whatiget(c: CallbackQuery):
    await c.message.answer(
        "📦 Вы получите:\n\n"
        "• bot.py — код\n"
        "• config.ini — настройки\n"
        "• README.md — инструкция\n\n"
        f"Поддержка: @{SELLER_USERNAME}",
        
    )
    await c.answer()

# === ОТЗЫВЫ ===

@dp.callback_query(F.data == "leave_review")
async def leave_review(c: CallbackQuery, state: FSMContext):
    await c.message.answer("⭐ Отзыв:")
    await state.set_state(FeedbackState.waiting_review)
    await c.answer()

@dp.callback_query(F.data == "leave_complaint")
async def leave_complaint(c: CallbackQuery, state: FSMContext):
    await c.message.answer("😢 Проблема:")
    await state.set_state(FeedbackState.waiting_complaint)
    await c.answer()

@dp.callback_query(F.data == "leave_idea")
async def leave_idea(c: CallbackQuery, state: FSMContext):
    await c.message.answer("💡 Идея:")
    await state.set_state(FeedbackState.waiting_idea)
    await c.answer()

@dp.message(FeedbackState.waiting_review)
async def save_review(m: Message, state: FSMContext):
    add_feedback(m.from_user.id, m.from_user.username or "unknown", "⭐ Отзыв", m.text)
    await m.answer("✅ Спасибо!")
    if ADMIN_ID:
        await bot.send_message(ADMIN_ID, f"⭐ Отзыв: {m.text}")
    await state.clear()

@dp.message(FeedbackState.waiting_complaint)
async def save_complaint(m: Message, state: FSMContext):
    add_feedback(m.from_user.id, m.from_user.username or "unknown", "😢 Жалоба", m.text)
    await m.answer("✅ Принято")
    if ADMIN_ID:
        await bot.send_message(ADMIN_ID, f"😢 Жалоба: {m.text}")
    await state.clear()

@dp.message(FeedbackState.waiting_idea)
async def save_idea(m: Message, state: FSMContext):
    add_feedback(m.from_user.id, m.from_user.username or "unknown", "💡 Идея", m.text)
    await m.answer("✅ Спасибо!")
    if ADMIN_ID:
        await bot.send_message(ADMIN_ID, f"💡 Идея: {m.text}")
    await state.clear()

# === ПОКУПКА ===

@dp.callback_query(F.data.startswith("select_"))
async def select_product(c: CallbackQuery, state: FSMContext):
    pid = c.data.replace("select_", "")
    if pid not in PRODUCTS:
        await c.answer("Ошибка")
        return
    await state.update_data(product_id=pid, free_mode=False)
    if pid == "bot_visitor":
        await c.message.answer("Имя / название:")
        await state.set_state(OrderState.entering_name)
    elif pid == "bot_quiz":
        await c.message.answer("Тема квиза:")
        await state.set_state(OrderState.entering_quiz_title)
    elif pid == "bot_notify":
        await c.message.answer("Название рассылки:")
        await state.set_state(OrderState.entering_channel_name)
    elif pid == "bot_shop":
        await c.message.answer("Название магазина:")
        await state.set_state(OrderState.entering_shop_name)
    await c.answer()

@dp.message(OrderState.entering_name)
async def get_name(m: Message, state: FSMContext):
    await state.update_data(name=m.text)
    await m.answer("Опишите услуги:")
    await state.set_state(OrderState.entering_about)

@dp.message(OrderState.entering_about)
async def get_about(m: Message, state: FSMContext):
    await state.update_data(about=m.text)
    await m.answer("Контакт (без @):")
    await state.set_state(OrderState.entering_contact)

@dp.message(OrderState.entering_contact)
async def get_contact(m: Message, state: FSMContext):
    await state.update_data(contact_username=m.text.replace("@","").strip())
    data = await state.get_data()
    if data.get("free_mode"):
        await generate_and_send(m, state)
    else:
        await show_invoice(m, state)

@dp.message(OrderState.entering_quiz_title)
async def get_quiz(m: Message, state: FSMContext):
    await state.update_data(quiz_title=m.text)
    data = await state.get_data()
    if data.get("free_mode"):
        await generate_and_send(m, state)
    else:
        await show_invoice(m, state)

@dp.message(OrderState.entering_channel_name)
async def get_channel(m: Message, state: FSMContext):
    await state.update_data(channel_name=m.text)
    data = await state.get_data()
    if data.get("free_mode"):
        await generate_and_send(m, state)
    else:
        await show_invoice(m, state)

async def show_invoice(m: Message, state: FSMContext):
    data = await state.get_data()
    pid = data.get("product_id")
    p = PRODUCTS.get(pid)
    if not p: return
    await bot.send_invoice(
        chat_id=m.chat.id,
        title=f"Бот: {p['name']}",
        description=p['desc'][:100],
        payload=pid,
        provider_token="",
        currency="XTR",
        prices=[LabeledPrice(label=p['name'], amount=p['price'])],
        start_parameter=f"buy_{pid}"
    )
    await state.set_state(OrderState.confirming)

@dp.pre_checkout_query()
async def pre_checkout(q: PreCheckoutQuery):
    await bot.answer_pre_checkout_query(q.id, ok=True)

@dp.message(F.successful_payment)
async def paid(m: Message, state: FSMContext):
    await generate_and_send(m, state)

async def generate_and_send(m: Message, state: FSMContext):
    try:
        data = await state.get_data()
        pid = data.get("product_id")
        p = PRODUCTS.get(pid, PRODUCTS.get("bot_visitor"))
        is_free = data.get("free_mode", False)
        
        await m.answer("⚙️ Генерирую бота...")
        
        prompt = p.get("prompt", "")
        prompt = (prompt
                  .replace("{name}", str(data.get("name", "Имя")))
                  .replace("{about}", str(data.get("about", "Услуги")))
                  .replace("{contact}", str(data.get("contact_username", "username")))
                  .replace("{quiz_title}", str(data.get("quiz_title", "Опрос")))
                  .replace("{channel_name}", str(data.get("channel_name", "Канал")))
                  .replace("{shop_name}", str(data.get("shop_name", "Магазин"))))
        
        ai_code, mode = await generate_with_ai(prompt, pid)
        if ai_code:
            code = ai_code
        else:
            template_func = HARDCODED_TEMPLATES.get(pid)
            if template_func:
                code = template_func(data)
                mode = "🔧 Шаблон"
            else:
                await m.answer("❌ Ошибка генерации. Поддержка: @" + SELLER_USERNAME)
                await state.clear()
                return
        
        if not _validate_generated_bot(code, pid):
            logger.error(f"Generated code for {pid} failed deep validation, falling back to template")
            template_func = HARDCODED_TEMPLATES.get(pid)
            if template_func:
                code = template_func(data)
                mode = "🔧 Шаблон (fallback)"
            else:
                await m.answer("❌ Не удалось сгенерировать код. Поддержка: @" + SELLER_USERNAME)
                await state.clear()
                return
        
        zip_data = build_zip(code)
        await m.answer_document(
            document=types.BufferedInputFile(file=zip_data, filename=f"{pid}.zip"),
            caption=f"🎉 Бот готов!\n\n{mode}\n\n⚡ Запуск за 5 минут!\nПоддержка: @{SELLER_USERNAME}",
        )
        
        if is_free:
            add_admin_gen(p['name'], str(data), mode)
        else:
            add_sale(m.from_user.id, m.from_user.username or "unknown", p['name'], p['price'], mode)
            if ADMIN_ID:
                await bot.send_message(ADMIN_ID, f"💰 Продажа: {p['name']} ({p['price']}⭐)")
        
        await state.clear()
    except Exception as e:
        logger.error(f"Error in generate_and_send: {e}", exc_info=True)
        await m.answer("❌ Произошла ошибка. Попробуйте позже или напишите в поддержку: @" + SELLER_USERNAME)
        await state.clear()

@dp.message(Command("generate"))
async def cmd_generate(m: Message):
    if m.from_user.id != ADMIN_ID:
        await m.answer("🔒 Только для создателя")
        return
    kb = types.InlineKeyboardMarkup(inline_keyboard=[
        [types.InlineKeyboardButton(text="🤖 Визитка", callback_data="genfree_bot_visitor")],
        [types.InlineKeyboardButton(text="📋 Квиз", callback_data="genfree_bot_quiz")],
        [types.InlineKeyboardButton(text="🔔 Рассылка", callback_data="genfree_bot_notify")],
        [types.InlineKeyboardButton(text="🛒 Магазин", callback_data="genfree_bot_shop")],
    ])
    await m.answer("🆓 Генерация:", reply_markup=kb)

@dp.message(Command("stats"))
async def cmd_stats(m: Message):
    if m.from_user.id != ADMIN_ID:
        await m.answer("🔒 Только для создателя")
        return
    users, sales, total, top_products, _, admin_gens, portfolio_count = get_stats()
    await m.answer(f"📊 Пользователей: {users}\n💰 Продаж: {sales}\n💵 Выручка: {total}⭐")

@dp.message(Command("models"))
async def cmd_models(m: Message):
    if m.from_user.id != ADMIN_ID: return
    await m.answer(f"Моделей: {len(WORKING_MODELS)}")

@dp.message(Command("refresh"))
async def cmd_refresh(m: Message):
    if m.from_user.id != ADMIN_ID: return
    global WORKING_MODELS
    new_models = fetch_free_models()
    if new_models:
        WORKING_MODELS = new_models
        await m.answer(f"✅ {len(new_models)} моделей")
    else:
        await m.answer("❌ Не удалось")

async def handle_ping(request):
    return web.Response(text="OK")

async def run_aiohttp():
    app = web.Application()
    app.router.add_get("/", handle_ping)
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "0.0.0.0", 8080)
    await site.start()

async def main():
    init_db()
    await run_aiohttp()
    logger.info(f"🚀 BOT FACTORY v9.0 запущен!")
    await dp.start_polling(bot)

if __name__ == "__main__":
    asyncio.run(main())
