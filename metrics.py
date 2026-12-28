"""Показатели и правила отбора товаров для утренней сводки."""

from dataclasses import dataclass
from enum import Enum
from statistics import mean

from sales import Sale

AD_LIMIT = 15          # % от выручки
STOCK_LIMIT = 7        # дней
URGENT_STOCK = 2       # дней
DROP_LIMIT = 30        # % от среднего за предыдущие дни
MIN_BASE_ORDERS = 5    # заказов в день до падения


class Signal(Enum):
    NO_STOCK = "no_stock"
    LOW_STOCK = "low_stock"
    ADS_WITHOUT_REVENUE = "ads_without_revenue"
    HIGH_AD_SHARE = "high_ad_share"
    ORDER_DROP = "order_drop"


@dataclass(frozen=True)
class Analysis:
    latest: Sale
    previous_avg: float
    ad_share: float | None
    stock_days: float | None
    order_change: float | None
    signals: tuple[Signal, ...]

    @property
    def urgent(self) -> bool:
        return (
            Signal.NO_STOCK in self.signals
            or Signal.ADS_WITHOUT_REVENUE in self.signals
            or (self.stock_days is not None and self.stock_days < URGENT_STOCK)
        )


def ad_share_pct(ads: int, revenue: int) -> float | None:
    return 100 * ads / revenue if revenue else None


def analyze_product(sales: list[Sale]) -> Analysis:
    """На входе история одного SKU по датам, уже проверенная в load_sales."""
    latest = sales[-1]
    # Для сравнения исключаем последний день, для запаса берём весь период.
    previous_avg = mean(day.orders for day in sales[:-1])
    daily_avg = mean(day.orders for day in sales)
    ad_share = ad_share_pct(latest.ads, latest.revenue)
    stock_days = latest.stock / daily_avg if daily_avg else None
    change = 100 * (latest.orders - previous_avg) / previous_avg if previous_avg else None

    signals = []
    if latest.stock == 0:
        signals.append(Signal.NO_STOCK)
    elif stock_days is not None and stock_days < STOCK_LIMIT:
        signals.append(Signal.LOW_STOCK)

    if latest.ads > 0 and latest.revenue == 0:
        signals.append(Signal.ADS_WITHOUT_REVENUE)
    elif ad_share is not None and ad_share > AD_LIMIT:
        signals.append(Signal.HIGH_AD_SHARE)

    # При пустом складе по числу заказов нельзя надёжно оценить спрос.
    if (
        latest.stock > 0
        and previous_avg >= MIN_BASE_ORDERS
        and change is not None
        and change <= -DROP_LIMIT
    ):
        signals.append(Signal.ORDER_DROP)

    return Analysis(latest, previous_avg, ad_share, stock_days, change, tuple(signals))


def priority(item: Analysis) -> tuple[bool, float, int, int, str]:
    # Запасы от недели и выше равнозначны для сортировки.
    days = float(STOCK_LIMIT)
    if item.latest.stock == 0:
        days = 0
    elif item.stock_days is not None:
        days = min(item.stock_days, STOCK_LIMIT)
    return not item.urgent, days, -len(item.signals), -item.latest.ads, item.latest.sku


def select_alerts(history: dict[str, list[Sale]]) -> list[Analysis]:
    results = [analyze_product(sales) for sales in history.values()]
    alerts = [item for item in results if item.signals]
    return sorted(alerts, key=priority)
