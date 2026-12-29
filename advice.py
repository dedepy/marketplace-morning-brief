"""Какую проверку предложить менеджеру первой."""

import json
from contextlib import closing
from http.client import HTTPConnection, HTTPException
from pathlib import Path

from metrics import Analysis, Signal

MODEL = "qwen2.5:3b"

BASE = {
    Signal.NO_STOCK: "Уточнить срок пополнения и проверить активную рекламу.",
    Signal.LOW_STOCK: "Сверить запас с датой ближайшей поставки.",
    Signal.ADS_WITHOUT_REVENUE: "Проверить доступность карточки и задержку учёта заказов.",
    Signal.HIGH_AD_SHARE: "Сравнить расходы и заказы по рекламным запросам.",
    Signal.ORDER_DROP: "Сравнить показы, цену и конверсию с предыдущими днями.",
}


def base_action(item: Analysis) -> str:
    """Первое действие для товара, если у менеджера нет уточнений."""
    signals = item.signals
    for signal in (Signal.NO_STOCK, Signal.ADS_WITHOUT_REVENUE, Signal.LOW_STOCK):
        if signal in signals:
            return BASE[signal]
    if Signal.ORDER_DROP in signals and Signal.HIGH_AD_SHARE in signals:
        return "Сверить цену и конверсию до изменения ставок."
    return BASE[signals[0]]


# Каждому событию соответствуют допустимые сигналы и одна безопасная проверка.
STOCK = {Signal.NO_STOCK, Signal.LOW_STOCK}
CONTEXT = {
    "arrival": (STOCK, "Уточнить у склада, когда товар после приёмки появится в продаже."),
    "delay": (STOCK, "Проверить новую дату поставки и остатки на других складах."),
    "promo_ended": (
        {Signal.ORDER_DROP},
        "Сравнить цену и конверсию до и после окончания скидки.",
    ),
    "bid_raised": (
        {Signal.HIGH_AD_SHARE},
        "Сравнить стоимость заказа до и после повышения ставок.",
    ),
    "listing_blocked": (
        {Signal.ORDER_DROP, Signal.ADS_WITHOUT_REVENUE},
        "Проверить статус карточки и уведомления о блокировке.",
    ),
}


def classify(notes: dict[str, str]) -> dict:
    """Один запрос к локальному серверу Ollama на все непустые заметки."""
    schema = {
        "type": "object",
        "properties": {
            "event": {"type": "string", "enum": [*CONTEXT, "none"]},
            "quote": {"type": "string"},
        },
        "required": ["event", "quote"],
        "additionalProperties": False,
    }
    prompt = Path(__file__).with_name("prompt.txt").read_text(encoding="utf-8")
    payload = {
        "model": MODEL,
        "stream": False,
        "options": {"temperature": 0, "num_predict": 1024},
        "messages": [
            {"role": "system", "content": prompt},
            {"role": "user", "content": json.dumps(notes, ensure_ascii=False)},
        ],
        "format": {
            "type": "object",
            "properties": {key: schema for key in notes},
            "required": list(notes),
            "additionalProperties": False,
        },
    }
    # Прямое подключение к локальному процессу, без прокси и перенаправлений.
    with closing(HTTPConnection("127.0.0.1", 11434, timeout=45)) as connection:
        connection.request(
            "POST", "/api/chat", json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            {"Content-Type": "application/json"},
        )
        response = connection.getresponse()
        if response.status != 200:
            raise HTTPException(response.status)
        result = json.load(response)
    if (
        not isinstance(result, dict)
        or result.get("done") is not True
        or result.get("done_reason") == "length"
    ):
        raise ValueError("Неполный ответ модели")
    replies = json.loads(result["message"]["content"])
    if not isinstance(replies, dict):
        raise ValueError("Ожидался JSON-объект")
    return replies


def checked_action(item: Analysis, answer: object) -> str | None:
    """Текст от модели в сводку не попадает, даже если он выглядит правдоподобно."""
    if not isinstance(answer, dict) or set(answer) != {"event", "quote"}:
        return None
    event, quote = answer["event"], answer["quote"]
    if not isinstance(event, str) or event not in CONTEXT:
        return None
    if not isinstance(quote, str) or len(quote.strip()) < 5 or quote not in item.latest.note:
        return None
    allowed, action = CONTEXT[event]
    if STOCK.intersection(item.signals) and allowed != STOCK:
        return None
    if allowed.isdisjoint(item.signals):
        return None
    return action


def recommend(alerts: list[Analysis], use_ai: bool) -> tuple[dict[str, str], str]:
    actions = {item.latest.sku: base_action(item) for item in alerts}
    if not use_ai:
        return actions, "Рекомендации по правилам."
    cases = {f"N{i}": a for i, a in enumerate(alerts, 1) if a.latest.note}
    if not cases:
        return actions, "Нет заметок по выбранным товарам. Модель не вызывалась."

    try:
        replies = classify({key: a.latest.note for key, a in cases.items()})
    except ConnectionRefusedError:
        return actions, "Ollama не запущена. Применены правила."
    except TimeoutError:
        return actions, "Истекло время ожидания Ollama. Применены правила."
    except (OSError, HTTPException, ValueError, TypeError, KeyError):
        return actions, f"Проверьте Ollama и модель {MODEL}. Применены правила."

    used = []
    for key, item in cases.items():
        action = checked_action(item, replies.get(key))
        if action:
            actions[item.latest.sku] = action
            used.append(item.latest.sku)
    status = f"AI ({MODEL}): рекомендаций по заметкам {len(used)}/{len(cases)}"
    if used:
        status += " (" + ", ".join(used) + ")"
    return actions, status
