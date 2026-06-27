"""
BOT-FACTORY v5.0 — РАБОЧАЯ ВЕРСИЯ
PythonAnywhere, aiohttp антисон, OpenRouter + шаблоны
Оплата Telegram Stars
"""
import asyncio, logging, zipfile, io, re, os, json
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

DEFAULT_MODELS = [
    "google/gemini-2.0-flash-lite-001",
    "google/gemini-flash-1.5",
    "deepseek/deepseek-chat-v3-0324:free",
    "meta-llama/llama-3.3-70b-instruct:free",
    "mistralai/mistral-7b-instruct:free",
    "qwen/qwen-2.5-72b-instruct:free",
]

MODEL_LIST_FILE = os.path.join(os.path.dirname(__file__), "working_models.json")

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
        "desc": "Визитка: фото, услуги, контакты. Для фрилансеров.",
        "price": 199,
        "prompt": "Напиши код Telegram бота на aiogram 3.x. Бот-визитка. Имя: {name}. Услуги: {about}. Контакт: @{contact}. При /start выводит инфу и 3 инлайн-кнопки: Связаться (url t.me/{contact}), Портфолио (url t.me/{contact}), Отзывы (callback_data=reviews). ТОЛЬКО ЧИСТЫЙ КОД PYTHON БЕЗ ПОЯСНЕНИЙ. Токен из config.ini."
    },
    "bot_quiz": {
        "name": "📋 Бот-Квиз",
        "desc": "Опросник на 5 вопросов. Ответы сохраняются.",
        "price": 349,
        "prompt": "Напиши код Telegram бота на aiogram 3.x. Опросник: {quiz_title}. 5 вопросов через FSM. Ответы сохраняются в словарь. После 5 вопроса выводит все ответы. ТОЛЬКО ЧИСТЫЙ КОД PYTHON БЕЗ ПОЯСНЕНИЙ. Токен из config.ini."
    },
    "bot_notify": {
        "name": "🔔 Бот-Рассылка",
        "desc": "Сбор подписчиков + админская рассылка.",
        "price": 449,
        "prompt": "Напиши код Telegram бота на aiogram 3.x. Рассылка: {channel_name}. /start добавляет юзера в SQLite. Команда /send доступна только ADMIN_ID из config.ini, рассылает текст всем. ТОЛЬКО ЧИСТЫЙ КОД PYTHON БЕЗ ПОЯСНЕНИЙ. Токен и ADMIN_ID из config.ini."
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
'''
}

class OrderState(StatesGroup):
    entering_name = State()
    entering_about = State()
    entering_contact = State()
    entering_quiz_title = State()
    entering_channel_name = State()
    confirming = State()

async def generate_with_ai(prompt):
    if not OPENROUTER_KEY:
        return None, "Ключ OpenRouter не задан"
    reset_model_index()
    while True:
        model = get_next_model()
        if model is None:
            break
        try:
            client = AsyncOpenAI(base_url="https://openrouter.ai/api/v1", api_key=OPENROUTER_KEY, timeout=30)
            response = await client.chat.completions.create(
                model=model,
                messages=[
                    {"role": "system", "content": "Ты senior Python разработчик. Отвечай ТОЛЬКО чистым кодом без пояснений."},
                    {"role": "user", "content": prompt}
                ],
                temperature=0.2, max_tokens=2500
            )
            code = response.choices[0].message.content.strip()
            code = re.sub(r'^```(?:python)?\s*\n?', '', code)
            code = re.sub(r'\n?```\s*$', '', code)
            if 'import' in code and 'def ' in code and 'config.ini' in code:
                return code, f"ИИ: {model}"
        except:
            continue
    return None, "Все модели ИИ упали"

def build_zip(code):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, 'w', zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("bot.py", code)
        zf.writestr("config.ini", "[BOT]\nTOKEN = YOUR_BOT_TOKEN_HERE\nADMIN_ID = YOUR_TELEGRAM_ID\n")
        zf.writestr("requirements.txt", "aiogram>=3.2.0\n")
        zf.writestr("README.md", f"""# Запуск бота за 5 минут
1. pythonanywhere.com → Files → загрузите bot.py, config.ini, requirements.txt
2. В config.ini вставьте токен от @BotFather и свой ID
3. Bash → pip install -r requirements.txt --user && python bot.py
4. cron-job.org → URL вашего домена → каждые 5 минут
Поддержка: @{SELLER_USERNAME}""")
    buffer.seek(0)
    return buffer.getvalue()

@dp.message(Command("start"))
async def start(m: Message):
    kb = types.InlineKeyboardMarkup(inline_keyboard=[
        [types.InlineKeyboardButton(text="🛍 Каталог ботов", callback_data="catalog")],
        [types.InlineKeyboardButton(text="❓ Как работает", callback_data="howto")],
        [types.InlineKeyboardButton(text="💬 Поддержка", url=f"https://t.me/{SELLER_USERNAME}")]
    ])
    await m.answer(
        f"🤖 BOT FACTORY v5.0\n\nСоздаю ботов под ключ. ИИ + шаблоны.\nОплата: Telegram Stars\nМоделей: {len(WORKING_MODELS)}",
        reply_markup=kb, parse_mode="Markdown"
    )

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
    await c.message.answer("1️⃣ Выбираете бота\n2️⃣ Вводите данные\n3️⃣ Оплачиваете звёздами\n4️⃣ Получаете ZIP\n5️⃣ Запускаете за 5 минут\n\nПоддержка: @" + SELLER_USERNAME)
    await c.answer()

@dp.callback_query(F.data.startswith("select_"))
async def select_product(c: CallbackQuery, state: FSMContext):
    pid = c.data.replace("select_", "")
    if pid not in PRODUCTS:
        await c.answer("Ошибка")
        return
    await state.update_data(product_id=pid)
    if pid == "bot_visitor":
        await c.message.answer("👤 Введите имя / название:")
        await state.set_state(OrderState.entering_name)
    elif pid == "bot_quiz":
        await c.message.answer("📋 Введите тему квиза:")
        await state.set_state(OrderState.entering_quiz_title)
    elif pid == "bot_notify":
        await c.message.answer("📢 Название рассылки:")
        await state.set_state(OrderState.entering_channel_name)
    await c.answer()

@dp.message(OrderState.entering_name)
async def get_name(m: Message, state: FSMContext):
    await state.update_data(name=m.text)
    await m.answer("📝 Опишите услуги:")
    await state.set_state(OrderState.entering_about)

@dp.message(OrderState.entering_about)
async def get_about(m: Message, state: FSMContext):
    await state.update_data(about=m.text)
    await m.answer("📞 Telegram username (без @):")
    await state.set_state(OrderState.entering_contact)

@dp.message(OrderState.entering_contact)
async def get_contact(m: Message, state: FSMContext):
    await state.update_data(contact_username=m.text.replace("@","").strip())
    await show_invoice(m, state)

@dp.message(OrderState.entering_quiz_title)
async def get_quiz(m: Message, state: FSMContext):
    await state.update_data(quiz_title=m.text)
    await show_invoice(m, state)

@dp.message(OrderState.entering_channel_name)
async def get_channel(m: Message, state: FSMContext):
    await state.update_data(channel_name=m.text)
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
    pid = m.successful_payment.invoice_payload
    data = await state.get_data()
    p = PRODUCTS.get(pid, PRODUCTS.get("bot_visitor"))
    await m.answer(f"⚙️ Генерирую бота...")
    prompt = p.get("prompt","").format(
        name=data.get("name","Имя"),
        about=data.get("about","Услуги"),
        contact=data.get("contact_username","username"),
        quiz_title=data.get("quiz_title","Опрос"),
        channel_name=data.get("channel_name","Канал")
    )
    ai_code, mode = await generate_with_ai(prompt)
    if ai_code:
        code = ai_code
    else:
        template_func = HARDCODED_TEMPLATES.get(pid)
        if template_func:
            code = template_func(data)
            mode = "Шаблон (ИИ упал)"
        else:
            await m.answer("❌ Ошибка. Поддержка: @" + SELLER_USERNAME)
            await state.clear()
            return
    zip_data = build_zip(code)
    await m.answer_document(
        document=types.BufferedInputFile(file=zip_data, filename=f"{pid}.zip"),
        caption=f"🎉 *Бот готов!*\n\n{mode}\n\n📦 В архиве: bot.py, config.ini, README.md\n⚡ Запуск за 5 минут!\nПоддержка: @{SELLER_USERNAME}",
        parse_mode="Markdown"
    )
    if ADMIN_ID:
        await bot.send_message(ADMIN_ID, f"💰 Продажа: {p['name']} ({p['price']}⭐)\nПокупатель: @{m.from_user.username or m.from_user.id}\nРежим: {mode}")
    await state.clear()

@dp.message(Command("models"))
async def cmd_models(m: Message):
    if m.from_user.id != ADMIN_ID: return
    text = f"Моделей: {len(WORKING_MODELS)}\n"
    for i, model in enumerate(WORKING_MODELS[:10], 1):
        text += f"{i}. {model}\n"
    await m.answer(text)

@dp.message(Command("refresh"))
async def cmd_refresh(m: Message):
    if m.from_user.id != ADMIN_ID: return
    global WORKING_MODELS
    new_models = fetch_free_models()
    if new_models:
        WORKING_MODELS = new_models
        await m.answer(f"✅ Обновлено! {len(new_models)} моделей")
    else:
        await m.answer("❌ Не удалось обновить")

async def handle_ping(request):
    return web.Response(text="OK")

async def run_aiohttp():
    app = web.Application()
    app.router.add_get("/", handle_ping)
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "0.0.0.0", 5050)
    await site.start()
    logger.info("Антисон запущен на порту 5050")

async def main():
    await run_aiohttp()
    logger.info(f"🚀 BOT FACTORY v5.0 запущен! Моделей: {len(WORKING_MODELS)}")
    logger.info(f"Продавец: @{SELLER_USERNAME}")
    await dp.start_polling(bot)

if __name__ == "__main__":
    asyncio.run(main())