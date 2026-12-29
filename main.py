"""Утренняя сводка по последнему дню выгрузки."""

import argparse
import csv
import sys
from html import escape
from pathlib import Path

from advice import recommend
from metrics import Analysis, Signal, ad_share_pct, select_alerts
from sales import Sale, load_sales
from telegram_delivery import TelegramError, send_brief, setup

SAMPLE = Path(__file__).parent / "data" / "sales.csv"


def rubles(amount: int) -> str:
    return f"{amount:,} руб.".replace(",", " ")


def number(value: float | None, digits: int = 2) -> str:
    if value is None:
        return "н/д"
    return f"{value:.{digits}f}".rstrip("0").rstrip(".").replace(".", ",")


def describe(item: Analysis) -> str:
    day = item.latest
    facts = []
    if Signal.NO_STOCK in item.signals:
        facts.append("товар закончился")
    elif Signal.LOW_STOCK in item.signals:
        facts.append(f"запас на {number(item.stock_days)} дн. ({day.stock} шт.)")
    if Signal.ADS_WITHOUT_REVENUE in item.signals:
        facts.append(f"реклама {rubles(day.ads)} при нулевой выручке")
    elif Signal.HIGH_AD_SHARE in item.signals:
        facts.append(f"ДРР {number(item.ad_share)}% ({rubles(day.ads)})")
    if Signal.ORDER_DROP in item.signals:
        facts.append(
            f"заказы {day.orders} при среднем {number(item.previous_avg)} "
            f"({number(item.order_change)}%)"
        )
    return ", ".join(facts)


def build_brief(
    history: dict[str, list[Sale]],
    alerts: list[Analysis],
    actions: dict[str, str],
    *,
    telegram: bool = False,
) -> str:
    """Собираем один текст, чтобы терминал и Telegram показывали одни и те же факты."""
    latest = [sales[-1] for sales in history.values()]
    revenue = sum(day.revenue for day in latest)
    ads = sum(day.ads for day in latest)
    share = ad_share_pct(ads, revenue)
    ratio = f"{number(share, digits=1)}%" if share is not None else "нет выручки"
    heading = f"Утренняя сводка за {latest[0].day:%d.%m.%Y}"
    lines = [
        f"<b>{heading}</b>" if telegram else heading,
        f"Заказы: {sum(day.orders for day in latest)} | Выручка: {rubles(revenue)}",
        f"Реклама: {rubles(ads)} | ДРР: {ratio}",
        f"Требуют внимания: {len(alerts)} из {len(history)}",
    ]
    for urgent, title in [(True, "Срочно"), (False, "Проверить")]:
        group = [item for item in alerts if item.urgent == urgent]
        if not group:
            continue
        if telegram:
            marker = "🔴" if urgent else "🟠"
            title = f"{marker} <b>{title}</b>"
        lines.extend(["", title])
        for item in group:
            sku = item.latest.sku
            label = f"<code>{escape(sku)}</code>" if telegram else sku
            tip = actions[sku]
            lines.append(f"{label} — {describe(item)}")
            lines.append("→ " + escape(tip) if telegram else "  " + tip)
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("csv", type=Path, nargs="?", default=SAMPLE)
    parser.add_argument(
        "--ai", action="store_true", help="Уточнить действия по заметкам через Ollama"
    )
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--setup-telegram", action="store_true", help="Привязать личный чат")
    mode.add_argument("--send", action="store_true", help="Отправить сводку в Telegram")
    args = parser.parse_args()
    if args.setup_telegram:
        try:
            setup()
        except TelegramError as exc:
            parser.exit(1, f"Telegram: {exc}\n")
        return

    try:
        history = load_sales(args.csv)
    except (OSError, ValueError, csv.Error) as exc:
        parser.exit(1, f"Ошибка загрузки: {exc}\n")

    alerts = select_alerts(history)
    actions, status = recommend(alerts, args.ai)
    print(status, file=sys.stderr)
    print(build_brief(history, alerts, actions))
    if args.send:
        try:
            send_brief(build_brief(history, alerts, actions, telegram=True))
        except TelegramError as exc:
            parser.exit(1, f"Telegram: {exc}\n")
        print("Telegram подтвердил отправку сводки.", file=sys.stderr)


if __name__ == "__main__":
    main()
