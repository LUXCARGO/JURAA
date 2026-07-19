# -*- coding: utf-8 -*-
"""
Telegram-бот для park.jura.tj
------------------------------
Что делает:
1. По команде /start просит логин и пароль от аккаунта на park.jura.tj
2. Логинится на сайте и сохраняет сессию (cookies) для этого пользователя
3. Показывает постоянную кнопку "🔍 Узнать количество"
4. По нажатию заходит на главную страницу личного кабинета и парсит
   количество звонков за сегодня и за месяц, присылает сообщение

ВАЖНО (нужно доработать под реальный сайт):
- Поля формы логина (name="..." у <input>) — сейчас placeholder'ы
- URL логина и URL главной страницы — нужно проверить в браузере
- Селекторы, откуда брать "звонки за сегодня/месяц" — нужно посмотреть
  в HTML-коде страницы (или в её API, если данные подгружаются через JS/AJAX)

Как найти нужные данные:
1. Открой park.jura.tj в браузере, открой DevTools (F12) -> вкладка Network
2. Введи логин/пароль и нажми "Войти", посмотри запрос (Request),
   с каким URL и какими полями (form data) он уходит
3. На главной странице найди, где число звонков — либо в HTML (тогда парсим
   через BeautifulSoup по классу/id), либо это отдельный XHR/fetch запрос
   с JSON-ответом (тогда парсим проще, через response.json())
"""

import asyncio
import logging
import os

import requests
from bs4 import BeautifulSoup

from aiogram import Bot, Dispatcher, F, Router
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.filters import Command, StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import (
    Message,
    ReplyKeyboardMarkup,
    KeyboardButton,
    ReplyKeyboardRemove,
)

# ------------------------------------------------------------------
# Настройки
# ------------------------------------------------------------------

BOT_TOKEN = os.getenv("BOT_TOKEN", "ВСТАВЬ_СЮДА_ТОКЕН_ОТ_BOTFATHER")

# TODO: проверь реальные адреса в браузере (DevTools -> Network)
LOGIN_URL = "https://park.jura.tj/login"          # страница/эндпоинт входа
HOME_URL = "https://park.jura.tj/dashboard"       # главная страница ЛК

# TODO: подставь реальные name= полей формы входа
LOGIN_FORM_FIELDS = {
    "login_field_name": "login",       # напр. name="login" или name="phone"
    "password_field_name": "password", # напр. name="password"
}

logging.basicConfig(level=logging.INFO)

# ------------------------------------------------------------------
# Хранилище пользовательских сессий (в оперативной памяти)
# При перезапуске бота все войдут заново — это нормально и безопаснее,
# чем хранить пароли на диске в открытом виде.
# ------------------------------------------------------------------

user_sessions: dict[int, requests.Session] = {}

MAIN_BUTTON_TEXT = "🔍 Узнать количество"

main_keyboard = ReplyKeyboardMarkup(
    keyboard=[[KeyboardButton(text=MAIN_BUTTON_TEXT)]],
    resize_keyboard=True,
    is_persistent=True,  # кнопка остаётся под полем ввода постоянно
)


class AuthStates(StatesGroup):
    waiting_login = State()
    waiting_password = State()


router = Router()


# ------------------------------------------------------------------
# Логика работы с сайтом
# ------------------------------------------------------------------

def login_to_site(login: str, password: str) -> requests.Session | None:
    """
    Пытается войти на park.jura.tj с указанными логином и паролем.
    Возвращает requests.Session с активными cookies при успехе, иначе None.
    """
    session = requests.Session()
    session.headers.update(
        {
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/124.0 Safari/537.36"
            )
        }
    )

    try:
        # Некоторые сайты требуют сначала загрузить страницу логина,
        # чтобы получить CSRF-токен из скрытого поля формы.
        login_page = session.get(LOGIN_URL, timeout=15)
        login_page.raise_for_status()

        # TODO: если на странице есть csrf-токен, распарси его отсюда, пример:
        # soup = BeautifulSoup(login_page.text, "html.parser")
        # csrf_token = soup.find("input", {"name": "csrf_token"})["value"]

        payload = {
            LOGIN_FORM_FIELDS["login_field_name"]: login,
            LOGIN_FORM_FIELDS["password_field_name"]: password,
            # "csrf_token": csrf_token,  # если нужно
        }

        response = session.post(LOGIN_URL, data=payload, timeout=15)
        response.raise_for_status()

        # TODO: определи признак успешного входа. Варианты:
        # - редирект на HOME_URL (проверь response.url)
        # - в тексте страницы нет слова "неверный пароль" / есть имя юзера
        # - появилась cookie сессии (проверь session.cookies)
        if "logout" in response.text.lower() or response.url != LOGIN_URL:
            return session

        return None

    except requests.RequestException as e:
        logging.error(f"Ошибка при входе на сайт: {e}")
        return None


def get_call_stats(session: requests.Session) -> tuple[str, str] | None:
    """
    Заходит на главную страницу личного кабинета и достаёт
    количество звонков за сегодня и за месяц.
    Возвращает кортеж (звонки_сегодня, звонки_за_месяц) или None при ошибке.
    """
    try:
        response = session.get(HOME_URL, timeout=15)
        response.raise_for_status()

        soup = BeautifulSoup(response.text, "html.parser")

        # ------------------------------------------------------------
        # TODO: замени селекторы ниже на настоящие после осмотра HTML
        # страницы "Главная". Например, если в HTML есть:
        # <div class="calls-today">128</div>
        # <div class="calls-month">3400</div>
        # то нужно писать soup.find("div", class_="calls-today").text
        # ------------------------------------------------------------

        calls_today_el = soup.select_one(".calls-today")  # PLACEHOLDER
        calls_month_el = soup.select_one(".calls-month")  # PLACEHOLDER

        if calls_today_el is None or calls_month_el is None:
            logging.error("Не найдены элементы со статистикой звонков на странице")
            return None

        calls_today = calls_today_el.get_text(strip=True)
        calls_month = calls_month_el.get_text(strip=True)

        return calls_today, calls_month

    except requests.RequestException as e:
        logging.error(f"Ошибка при получении статистики: {e}")
        return None


# ------------------------------------------------------------------
# Хендлеры бота
# ------------------------------------------------------------------

@router.message(Command("start"))
async def cmd_start(message: Message, state: FSMContext):
    await state.set_state(AuthStates.waiting_login)
    await message.answer(
        "Привет! 👋\n"
        "Чтобы пользоваться ботом, введи свой логин от park.jura.tj",
        reply_markup=ReplyKeyboardRemove(),
    )


@router.message(StateFilter(AuthStates.waiting_login))
async def process_login(message: Message, state: FSMContext):
    await state.update_data(login=message.text.strip())
    await state.set_state(AuthStates.waiting_password)
    await message.answer("Теперь введи пароль:")


@router.message(StateFilter(AuthStates.waiting_password))
async def process_password(message: Message, state: FSMContext):
    data = await state.get_data()
    login = data.get("login")
    password = message.text.strip()

    # Рекомендуется сразу удалить сообщение с паролем из чата, чтобы оно
    # не оставалось у пользователя в переписке (не всегда возможно в группах,
    # но в личке с ботом — работает).
    try:
        await message.delete()
    except Exception:
        pass

    await message.answer("Пробую войти на сайт, подожди немного ⏳")

    session = await asyncio.to_thread(login_to_site, login, password)

    if session is None:
        await message.answer(
            "❌ Не удалось войти. Проверь логин и пароль и отправь /start ещё раз."
        )
        await state.clear()
        return

    user_sessions[message.from_user.id] = session
    await state.clear()

    await message.answer(
        "✅ Вход выполнен успешно!\n"
        "Теперь можешь нажать кнопку ниже, чтобы узнать количество звонков.",
        reply_markup=main_keyboard,
    )


@router.message(F.text == MAIN_BUTTON_TEXT)
async def handle_stats_button(message: Message):
    session = user_sessions.get(message.from_user.id)

    if session is None:
        await message.answer(
            "Сначала нужно авторизоваться. Отправь /start", reply_markup=ReplyKeyboardRemove()
        )
        return

    await message.answer("Проверяю данные на сайте... ⏳")

    stats = await asyncio.to_thread(get_call_stats, session)

    if stats is None:
        await message.answer(
            "❌ Не получилось получить данные. Возможно, сессия истекла — "
            "попробуй /start заново."
        )
        return

    calls_today, calls_month = stats

    text = (
        f"Звонки за сегодня: {calls_today} 📅\n"
        f"Звонки за месяц: {calls_month} 🗓️\n\n"
        f"Спасибо за использование нашего бота 😊"
    )
    await message.answer(text)


# ------------------------------------------------------------------
# Запуск бота
# ------------------------------------------------------------------

async def main():
    bot = Bot(token=BOT_TOKEN, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
    dp = Dispatcher(storage=MemoryStorage())
    dp.include_router(router)

    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())
