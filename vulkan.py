# bot.py
# VulkanBot — учебная версия с подробными комментариями (на русском)
# Функции:
# - Расчёт стыка (ввод в мм, вывод в мм)
# - Расчёт длины ленты в рулоне (ввод D,d в см, t в мм, вывод в метрах)
# - Классификация конвейерных лент (несколько разделов)
# - В памяти: FSM (без БД), локальный JSON для опциональной истории
# - Ограничение частоты расчётов (rate limit)
# - Логирование в файл с ротацией
# - UI: reply-клавиатура + "красивые" текстовые карточки с emoji (вариант 1)

# -----------------------
# Блок импортов и настроек
# -----------------------
# Здесь мы подключаем все необходимые библиотеки и делаем базовые настройки.
import os
import math
import time
import json
import asyncio
import logging
from collections import deque, defaultdict
from logging.handlers import RotatingFileHandler
from typing import Dict, Any, List

# dotenv — чтобы хранить токен бота в .env (удобно и безопасно)
from dotenv import load_dotenv

# aiogram — библиотека для работы с Telegram
from aiogram import Bot, Dispatcher
from aiogram.types import Message, ReplyKeyboardMarkup, KeyboardButton
from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton, CallbackQuery
from aiogram.filters import Command, StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import StatesGroup, State
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.client.default import DefaultBotProperties

# Загружаем переменные окружения из .env (например, BOT_TOKEN)
load_dotenv()

# Вставь свой токен в файл .env в той же папке, что и bot.py:
# BOT_TOKEN=123456:ABC-DEF...
BOT_TOKEN = os.getenv("BOT_TOKEN")
if not BOT_TOKEN:
    raise RuntimeError(
        "BOT_TOKEN не найден в .env — создай файл с BOT_TOKEN=... рядом с bot.py"
    )

# Имена файлов конфигурации/лога/истории — мы сохраняем историю локально в JSON
HISTORY_FILENAME = "history.json"
LOG_FILENAME = "vulkanbot.log"

# Лимит числа расчётов: сколько расчетов разрешено в минуту на одного пользователя
CALCS_PER_MINUTE = 6
# Сколько последних расчётов хранить в истории для пользователя
HISTORY_MAX_ITEMS = 50

# -----------------------
# Настройка логирования (RotatingFileHandler)
# -----------------------
# Здесь настраиваем логирование: вывод в консоль + файл с ротацией (чтобы логи не занимали весь диск).
logger = logging.getLogger("vulkanbot")
logger.setLevel(logging.INFO)

# Консольный хендлер
console_handler = logging.StreamHandler()
console_handler.setLevel(logging.INFO)
console_handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
logger.addHandler(console_handler)

# Файловый хендлер с ротацией: максимум 1MB на файл, 5 резервных файлов
file_handler = RotatingFileHandler(
    LOG_FILENAME, maxBytes=1_000_000, backupCount=5, encoding="utf-8"
)
file_handler.setLevel(logging.INFO)
file_handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
logger.addHandler(file_handler)

logger.info("Логирование инициализировано")

# -----------------------
# Инициализация бота и диспетчера (FSM в памяти)
# -----------------------
# Bot: реальный объект для общения с Telegram
bot = Bot(token=BOT_TOKEN, default=DefaultBotProperties(parse_mode="HTML"))

# Dispatcher: маршрутизирует входящие сообщения и хранит состояние FSM
dp = Dispatcher(storage=MemoryStorage())


# -----------------------
# Объявление состояний FSM
# -----------------------
# FSM (finite-state machine) помогает последовательно запрашивать данные у пользователя.
class CalcJointStates(StatesGroup):
    WAIT_WIDTH_MM = State()  # ждем ширину ленты (мм)
    WAIT_LAYERS = State()  # ждем число слоев (целое)


class CalcRollStates(StatesGroup):
    WAIT_D_CM = State()  # ждем наружный диаметр D (см)
    WAIT_d_cm = State()  # ждем внутренний диаметр d (см)
    WAIT_t_mm = State()  # ждем толщину t (мм)


# -----------------------
# Rate limiter (скользящее окно) — в памяти
# -----------------------
# Для каждого пользователя храним deque с метками времени (epoch seconds).
# При новом запросе удаляем устаревшие метки старше 60 секунд и проверяем длину deque.
_user_calc_timestamps: Dict[int, deque] = defaultdict(lambda: deque())


def is_allowed_calc(user_id: int) -> bool:
    """
    Возвращает True, если пользователь может выполнить новый расчёт;
    иначе False — превышен лимит CALCS_PER_MINUTE в окно 60 секунд.
    """
    now = time.time()
    window = 60.0
    dq = _user_calc_timestamps[user_id]
    # Убираем старые timestamps
    while dq and (now - dq[0]) > window:
        dq.popleft()
    if len(dq) >= CALCS_PER_MINUTE:
        return False
    dq.append(now)
    return True


# -----------------------
# Локальная история расчётов — асинхронно защищённая
# -----------------------
# Мы хотим хранить историю без БД — в JSON-файле. А чтобы не было гонок записи,
# используем asyncio.Lock.
_history_lock = asyncio.Lock()


async def append_history(user_id: int, entry: Dict[str, Any]) -> None:
    """
    Добавляет запись в историю пользователя в локальный JSON.
    Формирует структуру { "user_id": [entries...] }.
    Поддерживает ограничение HISTORY_MAX_ITEMS.
    """
    async with _history_lock:
        data = {}
        if os.path.exists(HISTORY_FILENAME):
            try:
                with open(HISTORY_FILENAME, "r", encoding="utf-8") as f:
                    data = json.load(f)
            except Exception as e:
                logger.warning("Не удалось прочитать history.json: %s", e)
                data = {}
        user_key = str(user_id)
        user_list = data.get(user_key, [])
        user_list.append(entry)
        # Обрезаем старые записи
        if len(user_list) > HISTORY_MAX_ITEMS:
            user_list = user_list[-HISTORY_MAX_ITEMS:]
        data[user_key] = user_list
        try:
            with open(HISTORY_FILENAME, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False, indent=2)
        except Exception as e:
            logger.error("Не удалось записать history.json: %s", e)


async def get_history(user_id: int) -> List[Dict[str, Any]]:
    """Возвращает список записей истории для пользователя."""
    async with _history_lock:
        if not os.path.exists(HISTORY_FILENAME):
            return []
        try:
            with open(HISTORY_FILENAME, "r", encoding="utf-8") as f:
                data = json.load(f)
            return data.get(str(user_id), [])
        except Exception as e:
            logger.error("Ошибка чтения history.json: %s", e)
            return []


# -----------------------
# UI: клавиатуры (reply)
# -----------------------


async def restore_menu(m: Message):
    """
    Форсит Telegram перерисовать reply-клавиатуру:
    сначала отправляем 'typing', затем сообщение с клавиатурой.
    Работает на всех клиентах.
    """
    try:
        await bot.send_chat_action(m.chat.id, "typing")
        await asyncio.sleep(0.1)
    except:
        pass

    await m.answer("Выбери действие в меню:", reply_markup=main_menu_kb())


# ReplyKeyboardMarkup — удобная клавиатура, показываемая в чате пользователю.
def main_menu_kb() -> ReplyKeyboardMarkup:
    """Главное меню — reply клавиатура."""
    kb = ReplyKeyboardMarkup(
        keyboard=[
            [
                KeyboardButton(text="📐 Расчёт стыка"),
                KeyboardButton(text="📏 Расчёт длины рулона"),
            ],
            [
                KeyboardButton(text="📚 Классификация лент"),
                KeyboardButton(text="🧾 История расчётов"),
            ],
            [KeyboardButton(text="ℹ️ Помощь / О боте")],
        ],
        # !!! ОШИБКА ИСПРАВЛЕНА ЗДЕСЬ !!!
        # resize_keyboard должен быть явно указан как именованный аргумент
        resize_keyboard=True,
    )
    return kb


def back_menu_kb() -> ReplyKeyboardMarkup:
    kb = ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text="⬅️ Назад"), KeyboardButton(text="🏠 Главное меню")]
        ],
        resize_keyboard=True,  # <--- ИСПРАВЛЕНО
    )
    return kb


def classification_kb() -> ReplyKeyboardMarkup:
    """Кнопки классификации."""
    kb = ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text="По материалу"), KeyboardButton(text="По назначению")],
            [
                KeyboardButton(text="По типу поверхности"),
                KeyboardButton(text="По конструкции"),
            ],
            [KeyboardButton(text="⬅️ Назад"), KeyboardButton(text="🏠 Главное меню")],
        ],
        # !!! ОШИБКА ИСПРАВЛЕНА ЗДЕСЬ !!!
        resize_keyboard=True,
    )
    return kb


# -----------------------
# Контент: классификация (тексты, которые бот будет выдавать)
# -----------------------
# Эти строки можно расширять, править и локализовать.
CLASS_BY_MATERIAL = """
📘 <b>Классификация по материалу</b>

1) <b>Резинотканевые (RT, РТЛ)</b>
 - Основа: текстильные корды, покрытие — резина.
 - Применение: общие транспортные линии, карьеры.
 - Пример маркировок: "3-400", "4-500" (число прокладок - прочность Н/мм).

2) <b>Резинокордные (EP / ST)</b>
 - Корд из полиэфира/полиамида (EP) или стального корда (ST).
 - Применение: большие нагрузки, длинные транспортеры.
 - Маркировки: "EP400/3", "ST1000".

3) <b>Полиуретановые / ПВХ (PU / PVC)</b>
 - Для пищевой и упаковочной промышленности.
 - Примеры: "PU-White", "PVC-Blue".
"""

CLASS_BY_PURPOSE = """
📘 <b>Классификация по назначению</b>

1) <b>Для сыпучих материалов</b> — карьеры, цемент, руда.
2) <b>Для пищевой промышленности</b> — моющиеся PU/PVC ленты.
3) <b>Для тяжёлых условий</b> — усиленные корды или стальной корд.
"""

CLASS_BY_SURFACE = """
📘 <b>Классификация по типу поверхности</b>

1) <b>Гладкая</b> — универсальная.
2) <b>Шеврон (Chevron)</b> — для подъёмов, высота отметки C-16, C-25 и т.д.
3) <b>Рифлёная / Diamond</b> — уменьшает проскальзывание.
"""

CLASS_BY_CONSTRUCTION = """
📘 <b>Классификация по конструкции</b>

1) <b>Плоские ленточные</b> — для упаковки и транспорта.
2) <b>Трубные</b> — сворачиваются в трубу для пылевых материалов.
3) <b>Модульные пластиковые</b> — моющиеся, для пищевой индустрии.
"""


# -----------------------
# Вспомогательные функции: форматирование и проверка чисел
# -----------------------
def fmt_mm(x: float) -> str:
    """Отформатировать миллиметры: если целое — без дроби."""
    if abs(x - round(x)) < 1e-9:
        return f"{int(round(x))} мм"
    return f"{round(x, 2)} мм"


def fmt_m(x: float) -> str:
    """Отформатировать метры с двумя знаками."""
    return f"{round(x, 2)} м"


def is_positive_number(s: str) -> bool:
    """Проверяет, что строка является положительным числом; поддерживает запятую."""
    try:
        v = float(s.replace(",", "."))
        return v > 0
    except:
        return False


def parse_number(s: str) -> float:
    """Парсит строку в float (заменяет запятую на точку)."""
    return float(s.replace(",", "."))


def format_card(title: str, lines: List[str]) -> str:
    """
    Формирует 'красивую' текстовую карточку с заголовком и строками.
    Использует emoji и простое оформление.
    """
    header = f"🔷 <b>{title}</b>\n" + "—" * 30
    body = "\n".join(lines)
    return f"{header}\n{body}"


# -----------------------
# Обработчики команд /start и /help
# -----------------------
@dp.message(Command(commands=["start"]))
async def cmd_start(m: Message, state: FSMContext):
    """
    /start — начальное приветствие.
    Очищаем FSM-состояние и показываем главное меню.
    """
    await state.clear()
    intro = (
        "Привет! Я <b>VulkanBot</b> — помощник для расчётов и классификации лент.\n"
        "Выбери действие в меню ниже."
    )
    await m.answer(intro, reply_markup=main_menu_kb())
    logger.info("Пользователь %s запустил бота", m.from_user.id)


@dp.message(Command(commands=["help"]))
async def cmd_help(m: Message):
    """
    /help — краткая инструкция.
    Здесь пишем основные правила ввода и единицы измерения.
    """
    txt = (
        "<b>Как пользоваться</b>\n"
        "1) Нажми кнопку в меню.\n"
        "2) Вводи числа по одному — бот задаст вопросы.\n\n"
        "<b>Единицы:</b>\n"
        "- Расчёт стыка: ввод в мм, результат в мм.\n"
        "- Расчёт рулона: D,d в см, t в мм — результат в метрах.\n\n"
        "История сохраняется локально (файл history.json).\n"
        "Если что-то пошло не так — нажми Главное меню."
    )
    await m.answer(txt, reply_markup=main_menu_kb())


# -----------------------
# FSM: обработчики расчёта стыка (в мм)
# -----------------------


@dp.message(StateFilter(CalcJointStates.WAIT_WIDTH_MM))
async def joint_wait_width(m: Message, state: FSMContext):
    """
    Первый шаг расчёта стыка: получаем ширину в мм.
    Выполняем валидацию и переводим в float.
    """
    txt = m.text.strip()
    if txt in ("⬅️ Назад", "🏠 Главное меню"):
        await state.clear()
        await m.answer("Отменено. Главное меню:", reply_markup=main_menu_kb())
        return

    if not is_positive_number(txt):
        await m.answer("Ошибка: введи положительное число в миллиметрах, например 800")
        return

    width_mm = parse_number(txt)
    if width_mm < 1 or width_mm > 1_000_000:
        await m.answer("Ширина вне допустимого диапазона.")
        return

    # Сохраняем в temp state и запрашиваем следующий ввод
    await state.update_data(width_mm=width_mm)
    await state.set_state(CalcJointStates.WAIT_LAYERS)
    await m.answer(
        "Теперь введи количество слоёв (целое число, например: 3):",
        reply_markup=back_menu_kb(),
    )


@dp.message(StateFilter(CalcJointStates.WAIT_LAYERS))
async def joint_wait_layers(m: Message, state: FSMContext):
    """
    Второй шаг расчёта стыка: получаем число слоёв, проверяем rate limit,
    выполняем расчёт и сохраняем в историю.
    """
    txt = m.text.strip()
    if txt in ("⬅️ Назад", "🏠 Главное меню"):
        await state.clear()
        await m.answer("Отменено. Главное меню:", reply_markup=main_menu_kb())
        return

    try:
        layers = int(txt)
    except:
        await m.answer("Ошибка: введи целое число слоёв, например 3")
        return

    if layers < 1 or layers > 50:
        await m.answer("Количество слоёв должно быть от 1 до 50.")
        return

    data = await state.get_data()
    width_mm = data.get("width_mm")
    if width_mm is None:
        await state.clear()
        await m.answer("Ошибка состояния. Начни заново.", reply_markup=main_menu_kb())
        return

    user_id = m.from_user.id
    # Проверяем, не превысил ли пользователь лимит расчётов
    if not is_allowed_calc(user_id):
        await m.answer(
            f"Превышен лимит: не более {CALCS_PER_MINUTE} расчётов в минуту. Попробуйте позже."
        )
        await state.clear()
        logger.info("Rate limit exceeded for user %s", user_id)
        return

    # Сам расчёт (всё в мм)
    kosina = width_mm / 4.0
    num_steps = layers - 1
    if num_steps == 0:
        length_step = None
        joint_length = kosina
    else:
        length_step = width_mm / num_steps
        joint_length = length_step * num_steps + kosina

    # Формируем "красивую" карточку
    lines = [
        f"Входные: ширина = {fmt_mm(width_mm)}, слоёв = {layers}",
        f"Косина = {fmt_mm(kosina)}",
        f"Кол-во ступеней = {num_steps}",
    ]
    if length_step is None:
        lines.append("При 1 слое ступеней нет; длина стыка = косина.")
    else:
        lines.append(f"Ширина ступени = {fmt_mm(length_step)}")
    lines.append(f"Длина стыка = {fmt_mm(joint_length)}")

    card = format_card("Результат расчёта стыка", lines)

    # Логируем и сохраняем в локальную историю
    summary = f"стык: width={width_mm}мм layers={layers} => joint={joint_length}мм"
    logger.info("User %s calc joint: %s", user_id, summary)
    await append_history(
        user_id,
        {
            "time": time.strftime("%Y-%m-%d %H:%M:%S"),
            "type": "стык",
            "inputs": {"width_mm": width_mm, "layers": layers},
            "result_mm": joint_length,
            "summary": summary,
        },
    )

    # Отправляем результат и возвращаем меню
    await m.answer(card, reply_markup=main_menu_kb())
    await state.clear()


# -----------------------
# FSM: обработчики расчёта рулона (ответ в метрах)
# -----------------------
@dp.message(StateFilter(CalcRollStates.WAIT_D_CM))
async def roll_wait_D(m: Message, state: FSMContext):
    """
    Шаг 1 рулона: ввод наружного диаметра D (см).
    Валидируем ввод и просим внутренний диаметр.
    """
    txt = m.text.strip()
    if txt in ("⬅️ Назад", "🏠 Главное меню"):
        await state.clear()
        await m.answer("Отменено. Главное меню:", reply_markup=main_menu_kb())
        return

    if not is_positive_number(txt):
        await m.answer("Ошибка: введи положительное число в сантиметрах, например 160")
        return

    D = parse_number(txt)
    if D <= 0 or D > 10000:
        await m.answer("Неверный наружный диаметр.")
        return

    await state.update_data(D_cm=D)
    await state.set_state(CalcRollStates.WAIT_d_cm)
    await m.answer(
        "Введи внутренний диаметр d в сантиметрах (например: 30):",
        reply_markup=back_menu_kb(),
    )


@dp.message(StateFilter(CalcRollStates.WAIT_d_cm))
async def roll_wait_d(m: Message, state: FSMContext):
    """
    Шаг 2 рулона: ввод внутреннего диаметра d (см).
    Валидируем: d < D.
    """
    txt = m.text.strip()
    if txt in ("⬅️ Назад", "🏠 Главное меню"):
        await state.clear()
        await m.answer("Отменено. Главное меню:", reply_markup=main_menu_kb())
        return

    if not is_positive_number(txt):
        await m.answer("Ошибка: введи положительное число в сантиметрах, например 30")
        return

    d = parse_number(txt)
    data = await state.get_data()
    D = data.get("D_cm")
    if D is None:
        await state.clear()
        await m.answer("Ошибка состояния. Начни заново.", reply_markup=main_menu_kb())
        return

    if d <= 0 or d >= D:
        await m.answer(
            "Ошибка: внутренний диаметр должен быть положительным и меньше наружного (d < D)."
        )
        return

    await state.update_data(d_cm=d)
    await state.set_state(CalcRollStates.WAIT_t_mm)
    await m.answer(
        "Введи толщину ленты t в миллиметрах (например: 3):",
        reply_markup=back_menu_kb(),
    )


@dp.message(StateFilter(CalcRollStates.WAIT_t_mm))
async def roll_wait_t(m: Message, state: FSMContext):
    """
    Шаг 3 рулона: ввод толщины t (мм). Затем вычисление длины L (в метрах).
    Формула: L (см) = π * (D^2 - d^2) / (4 * t_cm), где t_cm = t_mm / 10.
    """
    txt = m.text.strip()
    if txt in ("⬅️ Назад", "🏠 Главное меню"):
        await state.clear()
        await m.answer("Отменено. Главное меню:", reply_markup=main_menu_kb())
        return

    if not is_positive_number(txt):
        await m.answer("Ошибка: введи положительное число в миллиметрах, например 3")
        return

    t_mm = parse_number(txt)
    if t_mm <= 0 or t_mm > 100:
        await m.answer("Толщина выглядит неверной.")
        return

    data = await state.get_data()
    D = data.get("D_cm")
    d = data.get("d_cm")
    if D is None or d is None:
        await state.clear()
        await m.answer("Ошибка состояния. Начни заново.", reply_markup=main_menu_kb())
        return

    user_id = m.from_user.id
    # Проверяем лимит расчётов
    if not is_allowed_calc(user_id):
        await m.answer(
            f"Превышен лимит: не более {CALCS_PER_MINUTE} расчётов в минуту. Попробуйте позже."
        )
        await state.clear()
        logger.info("Rate limit exceeded for user %s", user_id)
        return

    # Пересчёт: t_mm -> t_cm
    t_cm = t_mm / 10.0
    # L в сантиметрах
    L_cm = math.pi * (D * D - d * d) / (4.0 * t_cm)
    L_m = L_cm / 100.0  # перевод в метры

    # Формируем карточку-ответ
    lines = [
        f"Входные: D = {D} см, d = {d} см, t = {t_mm} мм ({round(t_cm, 4)} см)",
        "Формула: L = π·(D² - d²) / (4·t)",
        f"Длина: {fmt_m(L_m)}",
    ]
    card = format_card("Результат расчёта длины рулона", lines)

    # Логируем и сохраняем в историю
    summary = f"рулон: D={D}см d={d}см t={t_mm}мм => L={round(L_m,2)}м"
    logger.info("User %s calc roll: %s", user_id, summary)
    await append_history(
        user_id,
        {
            "time": time.strftime("%Y-%m-%d %H:%M:%S"),
            "type": "рулон",
            "inputs": {"D_cm": D, "d_cm": d, "t_mm": t_mm},
            "result_m": L_m,
            "summary": summary,
        },
    )

    # Отправляем пользователю и очищаем состояние FSM
    await m.answer(card, reply_markup=main_menu_kb())
    await state.clear()


# -----------------------
# Inline callback (если пригодится) — пример обработчика
# -----------------------
@dp.callback_query(lambda c: c.data == "cls_back")
async def cb_cls_back(callback_query: CallbackQuery):
    """
    Пример обработки inline callback (если мы захотим добавить inline-кнопки).
    Сейчас просто возвращает меню классификации.
    """
    await callback_query.message.answer(
        "Возвращаю в меню классификации:", reply_markup=classification_kb()
    )
    await callback_query.answer()

    # -----------------------


# Главный роутер сообщений (меню)
# -----------------------
@dp.message()
async def main_menu_router(m: Message, state: FSMContext):
    """
    Обрабатываем основные кнопки меню.
    Если пользователь находится в FSM (ожидается ввод), то FSM-хендлеры примут сообщение.
    """
    text = m.text.strip()
    user_id = m.from_user.id

    # Навигация по меню
    if text in ("🏠 Главное меню", "⬅️ Назад"):
        await state.clear()
        await restore_menu(m)
        return

    if text == "📐 Расчёт стыка":
        # Устанавливаем состояние — ждём ширину в мм
        await state.set_state(CalcJointStates.WAIT_WIDTH_MM)
        await m.answer(
            "Введи ширину ленты в миллиметрах (например: 800):",
            reply_markup=back_menu_kb(),
        )
        return

    if text == "📏 Расчёт длины рулона":
        # Состояние для рулона: сначала вводим D
        await state.set_state(CalcRollStates.WAIT_D_CM)
        await m.answer(
            "Введи наружный диаметр D в сантиметрах (например: 160):",
            reply_markup=back_menu_kb(),
        )
        return

    if text == "📚 Классификация лент":
        await m.answer("Выбери раздел классификации:", reply_markup=classification_kb())
        return

    if text == "По материалу":
        await m.answer(CLASS_BY_MATERIAL, reply_markup=classification_kb())
        return

    if text == "По назначению":
        await m.answer(CLASS_BY_PURPOSE, reply_markup=classification_kb())
        return

    if text == "По типу поверхности":
        await m.answer(CLASS_BY_SURFACE, reply_markup=classification_kb())
        return

    if text == "По конструкции":
        await m.answer(CLASS_BY_CONSTRUCTION, reply_markup=classification_kb())
        return

    if text == "🧾 История расчётов":
        # Получаем историю из JSON и показываем последние записи
        history = await get_history(user_id)
        if not history:
            await m.answer("История расчётов пустая.", reply_markup=main_menu_kb())
            return
        last_items = history[-10:]
        lines = ["<b>Последние расчёты:</b>"]
        for it in reversed(last_items):
            ts = it.get("time", "")
            typ = it.get("type", "calc")
            summary = it.get("summary", "")
            lines.append(f"{ts} — <b>{typ}</b>: {summary}")
        await m.answer("\n".join(lines), reply_markup=main_menu_kb())
        return

    if text == "ℹ️ Помощь / О боте":
        await cmd_help(m)
        return

    # Если пользователь не в меню и не в FSM — просим выбрать действие
    current_state = await state.get_state()
    if current_state is None:
        await m.answer(
            "Не понял. Выбери действие в меню или нажми /help.",
            reply_markup=main_menu_kb(),
        )
    else:
        # Если есть текущее состояние — ничего не делаем здесь, FSM-обработчики заберут сообщение.
        return


# -----------------------
# Запуск бота (polling)
# -----------------------
async def main():
    """
    Точка входа: стартуем polling. Polling — самый простой способ держать бота онлайн.
    При завершении корректно закрываем сессию.
    """
    try:
        logger.info("Запуск VulkanBot (polling)...")
        await dp.start_polling(bot)
    finally:
        await bot.session.close()
        logger.info("Bot stopped")

        # -----------------------


# Fallback — восстанавливаем меню, если Telegram его "потерял"
# -----------------------
@dp.message()
async def fallback_restore_menu(m: Message):
    await restore_menu(m)


if __name__ == "__main__":
    # Запускаем главный цикл
    import asyncio

    asyncio.run(main())
