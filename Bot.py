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
TOKEN = config.get("BOT", "TOKEN")
ADMIN_ID = int(config.get("BOT", "ADMIN_ID", fallback="0"))
SELLER_USERNAME = config.get("BOT", "SELLER_USERNAME", fallback="support")
OPENROUTER_KEY = config.get("OPENROUTER", "API_KEY", fallback="")
MISTRAL_KEY = config.get("BACKUP_AI", "MISTRAL_KEY", fallback="")
DEEPSEEK_KEY = config.get("BACKUP_AI", "DEEPSEEK_KEY", fallback="")
QWEN_KEY = config.get("BACKUP_AI", "QWEN_KEY", fallback="")

DEFAULT_MODELS = [
    "google/gemini-2.0-flash-lite-001",
    "google/gemini-flash-1.5",
    "deepseek/deepseek-chat-v3-0324:free",
    "meta-llama/llama-3.3-70b-instruct:free",
    "mistralai/mistral-7b-instruct:free",
    "qwen/qwen-2.5-72b-instruct:free",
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
        return priority + others
    except:
        return []

def load_model_list():
    try:
        with open(MODEL_LIST_FILE, "r") as f:
            data = json.load(f)
            models = data.get("models", [])
            if models:
                return models
    except:
        pass
    models = fetch_free_models()
    if models:
        with open(MODEL_LIST_FILE, "w") as f:
            json.dump({"updated": str(datetime.now()), "count": len(models), "models": models}, f)
        return models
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

HARDCODED_TEMPLATES = {
    "bot_visitor": lambda d: f'''import asyncio, logging
from aiogram import Bot, Dispatcher, types
from aiogram.filters import Command
from configparser import ConfigParser
logging.basicConfig(level=logging.INFO)
c=ConfigParser();c.read("config.ini")
bot=Bot(token=c.get("BOT","TOKEN"))
dp=Dispatcher()
@dp.message(Command("start"))
async def s(m:types.Message):
 t=f"👤 *{d.get('name','Имя')}*\\n\\n📝 {d.get('about','Услуги')}"
 k=types.InlineKeyboardMarkup(inline_keyboard=[
  [types.InlineKeyboardButton(text="📞 Связаться",url=f"https://t.me/{d.get('contact_username','username')}")],
  [types.InlineKeyboardButton(text="💼 Портфолио",url=f"https://t.me/{d.get('contact_username','username')}")],
  [types.InlineKeyboardButton(text="⭐ Отзывы",callback_data="r")]])
 await m.answer(t,parse_mode="Markdown",reply_markup=k)
@dp.callback_query(lambda c:c.data=="r")
async def r(c:types.CallbackQuery):await c.message.answer(f"⭐ Отзывы: @{d.get('contact_username','username')}");await c.answer()
async def main():await dp.start_polling(bot)
if __name__=="__main__":asyncio.run(main())
''',
    "bot_quiz": lambda d: f'''import asyncio, logging
from aiogram import Bot, Dispatcher, types
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.storage.memory import MemoryStorage
from configparser import ConfigParser
logging.basicConfig(level=logging.INFO)
c=ConfigParser();c.read("config.ini")
bot=Bot(token=c.get("BOT","TOKEN"))
dp=Dispatcher(storage=MemoryStorage())
class Q(StatesGroup):q1=State();q2=State();q3=State();q4=State();q5=State()
QS=["Вопрос 1","Вопрос 2","Вопрос 3","Вопрос 4","Вопрос 5"]
@dp.message(Command("start"))
async def s(m:types.Message,s:FSMContext):await m.answer(f"📋 *{d.get('quiz_title','Опрос')}*\\n{QS[0]}",parse_mode="Markdown");await s.set_state(Q.q1)
@dp.message(Q.q1)
async def a1(m:types.Message,s:FSMContext):await s.update_data(a1=m.text);await m.answer(QS[1]);await s.set_state(Q.q2)
@dp.message(Q.q2)
async def a2(m:types.Message,s:FSMContext):await s.update_data(a2=m.text);await m.answer(QS[2]);await s.set_state(Q.q3)
@dp.message(Q.q3)
async def a3(m:types.Message,s:FSMContext):await s.update_data(a3=m.text);await m.answer(QS[3]);await s.set_state(Q.q4)
@dp.message(Q.q4)
async def a4(m:types.Message,s:FSMContext):await s.update_data(a4=m.text);await m.answer(QS[4]);await s.set_state(Q.q5)
@dp.message(Q.q5)
async def a5(m:types.Message,s:FSMContext):
 dt=await s.get_data()
 r=f"✅ Спасибо!\\n\\nВаши ответы:\\n1. {{dt['a1']}}\\n2. {{dt['a2']}}\\n3. {{dt['a3']}}\\n4. {{dt['a4']}}\\n5. {{dt['a5']}}"
 await m.answer(r);await s.clear()
async def main():await dp.start_polling(bot)
if __name__=="__main__":asyncio.run(main())
''',
    "bot_notify": lambda d: f'''import asyncio, logging, sqlite3
from aiogram import Bot, Dispatcher, types
from aiogram.filters import Command
from configparser import ConfigParser
logging.basicConfig(level=logging.INFO)
c=ConfigParser();c.read("config.ini")
TOKEN=c.get("BOT","TOKEN");ADMIN_ID=int(c.get("BOT","ADMIN_ID","0"))
bot=Bot(token=TOKEN);dp=Dispatcher()
def init_db():conn=sqlite3.connect("subs.db");conn.execute("CREATE TABLE IF NOT EXISTS u(id INT PRIMARY KEY)");conn.commit();conn.close()
def add(uid):conn=sqlite3.connect("subs.db");conn.execute("INSERT OR IGNORE INTO u VALUES(?)",(uid,));conn.commit();conn.close()
def all_u():conn=sqlite3.connect("subs.db");rows=conn.execute("SELECT id FROM u").fetchall();conn.close();return [r[0] for r in rows]
@dp.message(Command("start"))
async def s(m:types.Message):add(m.from_user.id);await m.answer(f"🔔 Вы подписаны на *{d.get('channel_name','Рассылка')}*!",parse_mode="Markdown")
@dp.message(Command("send"))
async def send(m:types.Message):
 if m.from_user.id!=ADMIN_ID:return
 txt=m.text.replace("/send","").strip()
 if not txt:await m.answer("/send Текст");return
 cnt=0
 for uid in all_u():
  try:await bot.send_message(uid,txt);cnt+=1
  except:pass
 await m.answer(f"✅ Отправлено {{cnt}}")
async def main():init_db();await dp.start_polling(bot)
if __name__=="__main__":asyncio.run(main())
''',
    "bot_shop": lambda d: f'''import asyncio, logging
from aiogram import Bot, Dispatcher, types
from aiogram.filters import Command
from configparser import ConfigParser
logging.basicConfig(level=logging.INFO)
c=ConfigParser();c.read("config.ini")
TOKEN=c.get("BOT","TOKEN");ADMIN_ID=int(c.get("BOT","ADMIN_ID","0"))
bot=Bot(token=TOKEN);dp=Dispatcher()
PRODUCTS={{"Товар 1":"1000 руб","Товар 2":"2000 руб","Товар 3":"3000 руб"}}
@dp.message(Command("start"))
async def s(m:types.Message):
 t="🛒 *{d.get('shop_name','Магазин')}*\\n\\nВыберите товар:"
 kb=types.InlineKeyboardMarkup(inline_keyboard=[
  [types.InlineKeyboardButton(text=f"{{k}} - {{v}}",callback_data=f"buy_{{k}}")] for k,v in PRODUCTS.items()
 ]+[[types.InlineKeyboardButton(text="📞 Контакты",url=f"https://t.me/{d.get('contact_username','username')}")]])
 await m.answer(t,parse_mode="Markdown",reply_markup=kb)
@dp.callback_query(lambda c:c.data.startswith("buy_"))
async def buy(c:types.CallbackQuery):
 item=c.data.replace("buy_","")
 await c.message.answer(f"✅ Вы выбрали: {{item}} за {{PRODUCTS[item]}}\\nАдмин свяжется с вами.")
 await bot.send_message(ADMIN_ID,f"🛒 Новый заказ: {{item}} - {{PRODUCTS[item]}}\\nОт: @{{c.from_user.username or c.from_user.id}}")
 await c.answer()
async def main():await dp.start_polling(bot)
if __name__=="__main__":asyncio.run(main())
'''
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

async def try_openrouter(prompt):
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
                messages=[{"role": "system", "content": "Ты senior Python разработчик. Отвечай ТОЛЬКО чистым кодом."},
                          {"role": "user", "content": prompt}],
                temperature=0.2, max_tokens=2500
            )
            code = response.choices[0].message.content.strip()
            code = re.sub(r'^```(?:python)?\s*\n?', '', code)
            code = re.sub(r'\n?```\s*$', '', code)
            if 'import' in code and 'def ' in code and 'config.ini' in code:
                return code, f"✅ ИИ: {model}"
        except:
            continue
    return None, None

async def try_mistral(prompt):
    if not MISTRAL_KEY:
        return None, None
    try:
        client = AsyncOpenAI(base_url="https://api.mistral.ai/v1", api_key=MISTRAL_KEY, timeout=30)
        response = await client.chat.completions.create(
            model="mistral-small-latest",
            messages=[{"role": "system", "content": "Ты senior Python разработчик. Отвечай ТОЛЬКО чистым кодом."},
                      {"role": "user", "content": prompt}],
            temperature=0.2, max_tokens=2500
        )
        code = response.choices[0].message.content.strip()
        code = re.sub(r'^```(?:python)?\s*\n?', '', code)
        code = re.sub(r'\n?```\s*$', '', code)
        if 'import' in code and 'def ' in code:
            return code, "✅ ИИ: Mistral"
    except:
        pass
    return None, None

async def try_deepseek(prompt):
    if not DEEPSEEK_KEY:
        return None, None
    try:
        client = AsyncOpenAI(base_url="https://api.deepseek.com/v1", api_key=DEEPSEEK_KEY, timeout=30)
        response = await client.chat.completions.create(
            model="deepseek-chat",
            messages=[{"role": "system", "content": "Ты senior Python разработчик. Отвечай ТОЛЬКО чистым кодом."},
                      {"role": "user", "content": prompt}],
            temperature=0.2, max_tokens=2500
        )
        code = response.choices[0].message.content.strip()
        code = re.sub(r'^```(?:python)?\s*\n?', '', code)
        code = re.sub(r'\n?```\s*$', '', code)
        if 'import' in code and 'def ' in code:
            return code, "✅ ИИ: DeepSeek"
    except:
        pass
    return None, None

async def try_qwen(prompt):
    if not QWEN_KEY:
        return None, None
    try:
        client = AsyncOpenAI(base_url="https://dashscope.aliyuncs.com/compatible-mode/v1", api_key=QWEN_KEY, timeout=30)
        response = await client.chat.completions.create(
            model="qwen-turbo",
            messages=[{"role": "system", "content": "Ты senior Python разработчик. Отвечай ТОЛЬКО чистым кодом."},
                      {"role": "user", "content": prompt}],
            temperature=0.2, max_tokens=2500
        )
        code = response.choices[0].message.content.strip()
        code = re.sub(r'^```(?:python)?\s*\n?', '', code)
        code = re.sub(r'\n?```\s*$', '', code)
        if 'import' in code and 'def ' in code:
            return code, "✅ ИИ: Qwen"
    except:
        pass
    return None, None

async def generate_with_ai(prompt):
    result = await try_openrouter(prompt)
    if result and result[0]:
        return result
    result = await try_mistral(prompt)
    if result and result[0]:
        return result
    result = await try_deepseek(prompt)
    if result and result[0]:
        return result
    result = await try_qwen(prompt)
    if result and result[0]:
        return result
    return None, "❌ Все ИИ не ответили. Использую шаблон."

def build_zip(code):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, 'w', zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("bot.py", code)
        zf.writestr("config.ini", "[BOT]\nTOKEN = YOUR_BOT_TOKEN_HERE\nADMIN_ID = YOUR_TELEGRAM_ID\n")
        zf.writestr("requirements.txt", "aiogram>=3.2.0\n")
        zf.writestr("README.md", f"""🚀 КАК ЗАПУСТИТЬ БОТА ЗА 5 МИНУТ
========================================

📦 В АРХИВЕ (3 файла):
• bot.py — код бота
• config.ini — настройки
• README.md — инструкция

⚡ ШАГИ:
1. В @BotFather создай бота, скопируй токен
2. Зайди на render.com → New Web Service
3. Загрузи 3 файла
4. В config.ini замени YOUR_BOT_TOKEN_HERE на токен
5. Deploy

Поддержка: @{SELLER_USERNAME}
""")
    buffer.seek(0)
    return buffer.getvalue()

# === ОБРАБОТЧИКИ ===

@dp.message(Command("start"))
async def start(m: Message):
    add_user(m.from_user.id, m.from_user.username or "unknown")
    
    welcome_text = (
        "🤖 *BOT FACTORY v9.0*\n"
        "—————————————————\n"
        "🚀 *Создаю Telegram-ботов под ключ*\n\n"
        "📌 *Каталог:*\n"
        "• Визитка — 599⭐\n"
        "• Квиз — 999⭐\n"
        "• Рассылка — 1499⭐\n"
        "• Магазин — 1999⭐\n\n"
        "🧠 *Технология:*\n"
        "OpenRouter → Mistral → DeepSeek → Qwen\n"
        "Если ИИ упал — шаблон.\n\n"
        "👇 *Выберите действие:*"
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
    
    await m.answer(welcome_text, reply_markup=kb, parse_mode="Markdown")

# === АДМИН-ПАНЕЛЬ ===

@dp.callback_query(F.data == "admin_panel")
async def admin_panel(c: CallbackQuery):
    if c.from_user.id != ADMIN_ID:
        await c.answer("🔒 Только для создателя")
        return
    users, sales, total, top_products, last_sales, admin_gens, portfolio_count = get_stats()
    text = (
        f"👑 *АДМИН-ПАНЕЛЬ*\n"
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
    await c.message.answer(text, reply_markup=kb, parse_mode="Markdown")
    await c.answer()

@dp.callback_query(F.data == "stats")
async def stats(c: CallbackQuery):
    if c.from_user.id != ADMIN_ID:
        await c.answer("🔒 Только для создателя")
        return
    users, sales, total, top_products, last_sales, admin_gens, portfolio_count = get_stats()
    text = f"📊 *Статистика*\n\n👥 Пользователей: {users}\n💰 Продаж: {sales}\n💵 Выручка: {total} ⭐\n🆓 Генераций: {admin_gens}\n📂 Портфолио: {portfolio_count}"
    await c.message.answer(text, parse_mode="Markdown")
    await c.answer()

@dp.callback_query(F.data == "sales_history")
async def sales_history(c: CallbackQuery):
    if c.from_user.id != ADMIN_ID:
        await c.answer("🔒 Только для создателя")
        return
    conn = sqlite3.connect(DB_FILE)
    c = conn.cursor()
    c.execute("SELECT * FROM sales ORDER BY id DESC LIMIT 20")
    rows = c.fetchall()
    conn.close()
    if not rows:
        await c.message.answer("Продаж пока нет.")
    else:
        text = "*Продажи:*\n\n"
        total_sum = 0
        for s in rows:
            text += f"• {s[2]} — {s[3]} ({s[4]}⭐)\n"
            total_sum += s[4]
        text += f"\n💵 Итого: {total_sum} ⭐"
        await c.message.answer(text, parse_mode="Markdown")
    await c.answer()

@dp.callback_query(F.data == "test_ai")
async def test_ai(c: CallbackQuery):
    if c.from_user.id != ADMIN_ID:
        await c.answer("🔒 Только для создателя")
        return
    await c.message.answer("🧠 Тестирую ИИ...")
    prompt = "Напиши код Telegram бота на aiogram 3.x. Простая визитка. Имя: Тест. ТОЛЬКО КОД."
    code, mode = await generate_with_ai(prompt)
    if code:
        await c.message.answer(f"✅ Готово! Режим: {mode}")
    else:
        await c.message.answer(f"❌ {mode}")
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
        text = "*Отзывы:*\n\n"
        for r in rows:
            text += f"[{r[3]}] {r[4][:50]}\n"
        await c.message.answer(text, parse_mode="Markdown")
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
        text = "*Портфолио:*\n\n"
        for r in rows:
            text += f"• {r[2]} ({r[3]}) — {r[4]}\n"
        await c.message.answer(text, parse_mode="Markdown")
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
        await c.message.answer(f"*{p['name']}*\n{p['desc']}\nЦена: {p['price']}⭐", reply_markup=kb, parse_mode="Markdown")
    await c.answer()

@dp.callback_query(F.data == "howto")
async def howto(c: CallbackQuery):
    await c.message.answer("1️⃣ Выберите бота\n2️⃣ Введите данные\n3️⃣ Оплатите звёздами\n4️⃣ Получите ZIP\n5️⃣ Запустите")
    await c.answer()

@dp.callback_query(F.data == "whatiget")
async def whatiget(c: CallbackQuery):
    await c.message.answer(
        "📦 *Вы получите:*\n\n"
        "• bot.py — код\n"
        "• config.ini — настройки\n"
        "• README.md — инструкция\n\n"
        f"Поддержка: @{SELLER_USERNAME}",
        parse_mode="Markdown"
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
    data = await state.get_data()
    pid = data.get("product_id")
    p = PRODUCTS.get(pid, PRODUCTS.get("bot_visitor"))
    is_free = data.get("free_mode", False)
    
    await m.answer("⚙️ Генерирую бота...")
    
    prompt = p.get("prompt","").format(
        name=data.get("name","Имя"),
        about=data.get("about","Услуги"),
        contact=data.get("contact_username","username"),
        quiz_title=data.get("quiz_title","Опрос"),
        channel_name=data.get("channel_name","Канал"),
        shop_name=data.get("shop_name","Магазин")
    )
    ai_code, mode = await generate_with_ai(prompt)
    if ai_code:
        code = ai_code
    else:
        template_func = HARDCODED_TEMPLATES.get(pid)
        if template_func:
            code = template_func(data)
            mode = "🔧 Шаблон"
        else:
            await m.answer("❌ Ошибка. Поддержка: @" + SELLER_USERNAME)
            await state.clear()
            return
    
    zip_data = build_zip(code)
    await m.answer_document(
        document=types.BufferedInputFile(file=zip_data, filename=f"{pid}.zip"),
        caption=f"🎉 *Бот готов!*\n\n{mode}\n\n⚡ Запуск за 5 минут!\nПоддержка: @{SELLER_USERNAME}",
        parse_mode="Markdown"
    )
    
    if is_free:
        add_admin_gen(p['name'], str(data), mode)
    else:
        add_sale(m.from_user.id, m.from_user.username or "unknown", p['name'], p['price'], mode)
        if ADMIN_ID:
            await bot.send_message(ADMIN_ID, f"💰 Продажа: {p['name']} ({p['price']}⭐)")
    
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
