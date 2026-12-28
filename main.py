"""Проверка данных перед подготовкой утренней сводки."""

import argparse
import csv
from pathlib import Path

from sales import load_sales

SAMPLE = Path(__file__).parent / "data" / "sales.csv"


def rubles(amount: int) -> str:
    return f"{amount:,} руб.".replace(",", " ")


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
    print(f"Итоги за {latest[0].day:%d.%m.%Y}")
    print(f"Заказы: {sum(item.orders for item in latest)}")
    print(f"Выручка: {rubles(sum(item.revenue for item in latest))}")
    print(f"Реклама: {rubles(sum(item.ads for item in latest))}")


if __name__ == "__main__":
    main()
