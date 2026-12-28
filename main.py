"""Утренняя сводка по последнему дню выгрузки."""

import argparse
import csv
from pathlib import Path

from metrics import Analysis, Signal, ad_share_pct, select_alerts
from sales import load_sales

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
    return f"{day.sku} — " + ", ".join(facts)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("csv", type=Path, nargs="?", default=SAMPLE)
    args = parser.parse_args()
    try:
        history = load_sales(args.csv)
    except (OSError, ValueError, csv.Error) as exc:
        parser.exit(1, f"Ошибка загрузки: {exc}\n")

    latest = [sales[-1] for sales in history.values()]
    rows = sum(len(sales) for sales in history.values())
    days = rows // len(history)  # Для каждого артикула есть строка за каждый день.
    print(f"Товаров: {len(history)} | Дней: {days} | Строк: {rows}")
    revenue = sum(item.revenue for item in latest)
    ads = sum(item.ads for item in latest)
    share = ad_share_pct(ads, revenue)
    print(f"Итоги за {latest[0].day:%d.%m.%Y}")
    print(f"Заказы: {sum(item.orders for item in latest)}")
    print(f"Выручка: {rubles(revenue)}")
    print(f"Реклама: {rubles(ads)}")
    if share is None:
        print("ДРР магазина не определена при нулевой выручке")
    else:
        print(f"ДРР магазина: {number(share, digits=1)}%")

    alerts = select_alerts(history)
    print(f"Требуют внимания: {len(alerts)} из {len(history)}")
    for urgent, title in [(True, "Срочно"), (False, "Проверить")]:
        group = [item for item in alerts if item.urgent == urgent]
        if group:
            print(f"\n{title}")
            for item in group:
                print(describe(item))


if __name__ == "__main__":
    main()
