"""Одна строка выгрузки описывает один товар за один день."""

import csv
from dataclasses import dataclass
from datetime import date
from pathlib import Path

REQUIRED = {"date", "sku", "orders", "revenue", "ads", "stock"}


@dataclass(frozen=True)
class Sale:
    day: date
    sku: str
    orders: int
    revenue: int
    ads: int
    stock: int
    note: str = ""


def parse_sale(row: dict[str, str], line: int) -> Sale:
    """Проверить строку CSV и привести поля к нужным типам."""
    if None in row or None in row.values():
        raise ValueError(f"Строка {line}: проверьте число полей")
    sku = row["sku"].strip()
    if not sku:
        raise ValueError(f"Строка {line}: пустой артикул")
    if not sku.isprintable():
        raise ValueError(f"Строка {line}: артикул должен занимать одну строку")
    try:
        raw_date = row["date"].strip()
        day = date.fromisoformat(raw_date)
        if day.isoformat() != raw_date:
            raise ValueError
        sale = Sale(
            day=day,
            sku=sku,
            orders=int(row["orders"]),
            revenue=int(row["revenue"]),
            ads=int(row["ads"]),
            stock=int(row["stock"]),
            note=row.get("note", "").strip(),
        )
    except ValueError as exc:
        raise ValueError(f"Строка {line}: проверьте дату (ГГГГ-ММ-ДД) и целые числа") from exc
    if min(sale.orders, sale.revenue, sale.ads, sale.stock) < 0:
        raise ValueError(f"Строка {line}: отрицательное значение")
    return sale


def load_sales(path: Path) -> dict[str, list[Sale]]:
    """Сгруппировать товары и убедиться, что сравниваем одни и те же дни."""
    history: dict[str, list[Sale]] = {}
    seen = set()
    days = set()

    with path.open(encoding="utf-8-sig", newline="") as file:
        reader = csv.DictReader(file, strict=True)
        columns = reader.fieldnames or []
        missing = REQUIRED.difference(columns)
        if missing:
            raise ValueError(f"Нет столбцов: {', '.join(sorted(missing))}")
        if len(set(columns)) != len(columns):
            raise ValueError("Повторяются названия столбцов")

        for row in reader:
            sale = parse_sale(row, reader.line_num)
            key = (sale.day, sale.sku)
            if key in seen:
                raise ValueError(f"Строка {reader.line_num}: повтор {sale.sku} за {sale.day}")
            seen.add(key)
            days.add(sale.day)
            history.setdefault(sale.sku, []).append(sale)

    if not days:
        raise ValueError("Выгрузка не содержит данных")
    if len(days) not in (2, 3) or (max(days) - min(days)).days != len(days) - 1:
        raise ValueError("Нужны два или три последовательных дня")
    for sku, sales in history.items():
        gaps = days.difference(sale.day for sale in sales)
        if gaps:
            raise ValueError(f"{sku}: нет данных за {min(gaps)}")
        sales.sort(key=lambda sale: sale.day)
    return history
