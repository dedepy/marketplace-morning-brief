"""Разовая привязка личного чата и отправка одной сводки через Telegram Bot API."""

import json
import re
import secrets
import warnings
from contextlib import closing
from getpass import GetPassWarning, getpass
from html import unescape
from http.client import HTTPException, HTTPSConnection

SERVICE = "marketplace-morning-brief"
ACCOUNT = "telegram"
ERRORS = {
    400: "Telegram отклонил сообщение. Проверьте чат и формат сводки.",
    401: "Неверный или отозванный токен. Повторите настройку.",
    403: "Нет доступа к чату. Проверьте, не заблокирован ли бот.",
    404: "Проверьте токен бота и повторите настройку.",
    409: "Бот уже получает сообщения через webhook или другой процесс. Используйте отдельного бота.",
    429: "Telegram ограничил частоту запросов. Повторите позже.",
}


class TelegramError(Exception):
    """Сообщение для терминала без токена и адреса запроса."""


def api(token: str, method: str, **fields):
    # Токен входит в путь запроса. Не печатаем URL и ошибки HTTP-клиента.
    if not re.fullmatch(r"[0-9]+:[A-Za-z0-9_-]+", token):
        raise TelegramError("Проверьте формат токена от BotFather.")
    try:
        with closing(HTTPSConnection("api.telegram.org", timeout=15)) as conn:
            conn.request(
                "POST", f"/bot{token}/{method}",
                json.dumps(fields, ensure_ascii=False).encode("utf-8"),
                {"Content-Type": "application/json"},
            )
            response = conn.getresponse()
            data = json.load(response)
    except (OSError, HTTPException, ValueError):
        raise TelegramError("Нет подтверждения от Telegram. Проверьте соединение и чат.") from None

    if not isinstance(data, dict):
        raise TelegramError("Непонятный ответ Telegram. Проверьте чат.")
    if response.status != 200 or data.get("ok") is not True:
        code = data.get("error_code", response.status)
        if not isinstance(code, int):
            code = response.status
        raise TelegramError(ERRORS.get(code, "Запрос отклонён Telegram. Проверьте чат."))
    return data.get("result")


def credentials():
    # Анализ CSV и тесты работают и без установленного keyring.
    try:
        import keyring
    except ImportError:
        raise TelegramError("Установите keyring из requirements.txt.") from None
    return keyring


def private_chat(updates: list, code: str) -> int:
    """Выбираем чат по случайному коду, а не по порядку входящих сообщений."""
    matches = set()
    for update in updates:
        match update:
            case {"message": {
                "chat": {"type": "private", "id": int(chat_id)},
                "from": {"id": sender_id, "is_bot": False},
                "text": str(text),
            }}:
                if chat_id > 0 and sender_id == chat_id and text.strip() == code:
                    matches.add(chat_id)
    if len(matches) != 1:
        raise TelegramError("Не удалось однозначно определить чат. Запустите привязку заново.")
    return matches.pop()


def setup() -> None:
    store = credentials()
    with warnings.catch_warnings():
        warnings.simplefilter("error", GetPassWarning)
        try:
            token = getpass("Токен от BotFather (ввод скрыт): ").strip()
        except (GetPassWarning, EOFError):
            raise TelegramError("Откройте обычный терминал со скрытым вводом.") from None

    bot = api(token, "getMe")
    if not isinstance(bot, dict) or not bot.get("username"):
        raise TelegramError("Не удалось определить бота.")
    code = "brief-" + secrets.token_hex(5)
    print(f"Откройте личный чат с @{bot['username']} и нажмите «Запустить».")
    print(f"Отправьте боту отдельным сообщением только этот код: {code}")
    try:
        input("После отправки нажмите Enter здесь. ")
    except EOFError:
        raise TelegramError("Нужен интерактивный терминал.") from None
    updates = api(token, "getUpdates", timeout=3)
    if not isinstance(updates, list):
        raise TelegramError("Telegram не вернул список сообщений.")
    chat_id = private_chat(updates, code)
    # Обе части сохраняем одной записью только после успешной привязки.
    try:
        store.set_password(SERVICE, ACCOUNT, json.dumps([token, chat_id]))
    except Exception:
        raise TelegramError("Не удалось сохранить данные в хранилище ОС.") from None
    print("Личный чат привязан. Сводка пока не отправлялась.")


def send_brief(text: str) -> None:
    store = credentials()
    try:
        saved = store.get_password(SERVICE, ACCOUNT)
    except Exception:
        raise TelegramError("Не удалось открыть хранилище ОС.") from None
    if not saved:
        raise TelegramError("Сначала выполните настройку с флагом --setup-telegram.")
    try:
        pair = json.loads(saved)
        if not isinstance(pair, list):
            raise ValueError
        token, chat_id = pair
        if not isinstance(token, str) or type(chat_id) is not int or chat_id <= 0:
            raise ValueError
    except (ValueError, TypeError):
        raise TelegramError("Проверьте привязку через --setup-telegram.") from None

    plain = unescape(re.sub(r"</?(?:b|code)>", "", text))
    if not plain.strip() or len(plain) > 4096:
        raise TelegramError("Текст сводки должен содержать от 1 до 4096 символов.")
    # При потере ответа запрос не повторяем: первое сообщение уже могло дойти.
    message = api(
        token, "sendMessage", chat_id=chat_id, text=text,
        parse_mode="HTML", link_preview_options={"is_disabled": True},
    )
    match message:
        case {"message_id": int(mid), "chat": {"id": dest}} if mid > 0 and dest == chat_id:
            return
    raise TelegramError("Отправка не подтверждена. Перед повтором загляните в чат.")
