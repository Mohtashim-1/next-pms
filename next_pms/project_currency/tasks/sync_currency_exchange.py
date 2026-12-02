"""Daily currency exchange sync for EUR / USD / PKR (skips weekends & bank holidays)."""

from __future__ import annotations
import frappe
import requests
from frappe.utils import add_days, flt, getdate, today

# Both directions for company / report currencies
CURRENCY_PAIRS = (
    ("EUR", "USD"),
    ("USD", "EUR"),
    ("EUR", "PKR"),
    ("PKR", "EUR"),
    ("USD", "PKR"),
    ("PKR", "USD"),
)

FRANKFURTER_URL = "https://api.frankfurter.dev/v1/{date}"
# Free daily feed; used for PKR (not published by ECB/Frankfurter)
FAWAZ_URL = "https://cdn.jsdelivr.net/npm/@fawazahmed0/currency-api@{date}/v1/currencies/{base}.json"
FRANKFURTER_CURRENCIES = {"EUR", "USD"}


def sync_daily_eur_usd_rates(for_dates: list[str] | None = None):
    """
    Create Currency Exchange records for EUR/USD/PKR pairs.

    Runs daily via scheduler. Skips dates with no published ECB rate
    (weekends and bank holidays). Pass for_dates to backfill specific days.
    """
    dates = for_dates or [today()]
    created = []

    for date in dates:
        date = str(getdate(date))
        try:
            created.extend(_sync_for_date(date))
        except Exception:
            frappe.log_error(
                title=f"Currency exchange sync failed for {date}",
                message=frappe.get_traceback(),
            )

    return created


def sync_today_and_yesterday():
    """Backfill helper: sync today and yesterday."""
    return sync_daily_eur_usd_rates([today(), add_days(today(), -1)])


def _sync_for_date(date: str) -> list[str]:
    # Use ECB calendar as the holiday/weekend gate for all pairs
    if not _is_ecb_business_day(date):
        frappe.logger("currency_exchange_sync").info(
            f"Skipping {date}: weekend or bank holiday (no ECB rate)"
        )
        return []

    created = []
    for from_currency, to_currency in CURRENCY_PAIRS:
        rate = _fetch_rate(from_currency, to_currency, date)
        if not rate:
            frappe.logger("currency_exchange_sync").warning(
                f"No rate for {from_currency}->{to_currency} on {date}"
            )
            continue

        name = _upsert_currency_exchange(date, from_currency, to_currency, rate)
        if name:
            created.append(name)

    return created


def _is_ecb_business_day(date: str) -> bool:
    """True only when ECB published a rate for this exact date."""
    _, published_date = _fetch_frankfurter_rate("EUR", "USD", date)
    if not published_date:
        return False
    return str(getdate(published_date)) == str(getdate(date))


def _fetch_rate(from_currency: str, to_currency: str, date: str) -> float | None:
    if from_currency in FRANKFURTER_CURRENCIES and to_currency in FRANKFURTER_CURRENCIES:
        rate, _ = _fetch_frankfurter_rate(from_currency, to_currency, date)
        return rate
    return _fetch_fawaz_rate(from_currency, to_currency, date)


def _fetch_frankfurter_rate(
    from_currency: str, to_currency: str, date: str
) -> tuple[float | None, str | None]:
    url = FRANKFURTER_URL.format(date=date)
    response = requests.get(
        url,
        params={"base": from_currency, "symbols": to_currency},
        timeout=15,
    )
    response.raise_for_status()
    payload = response.json()
    rate = payload.get("rates", {}).get(to_currency)
    return (flt(rate) if rate is not None else None, payload.get("date"))


def _fetch_fawaz_rate(from_currency: str, to_currency: str, date: str) -> float | None:
    url = FAWAZ_URL.format(date=date, base=from_currency.lower())
    response = requests.get(url, timeout=15)
    response.raise_for_status()
    payload = response.json()
    rates = payload.get(from_currency.lower()) or {}
    rate = rates.get(to_currency.lower())
    return flt(rate) if rate is not None else None


def _upsert_currency_exchange(
    date: str, from_currency: str, to_currency: str, rate: float
) -> str | None:
    existing = frappe.db.get_value(
        "Currency Exchange",
        {
            "date": date,
            "from_currency": from_currency,
            "to_currency": to_currency,
            "for_buying": 1,
            "for_selling": 1,
        },
        ["name", "exchange_rate"],
        as_dict=True,
    )

    if existing:
        if flt(existing.exchange_rate) != flt(rate):
            frappe.db.set_value("Currency Exchange", existing.name, "exchange_rate", flt(rate))
        return existing.name

    doc = frappe.get_doc(
        {
            "doctype": "Currency Exchange",
            "date": date,
            "from_currency": from_currency,
            "to_currency": to_currency,
            "exchange_rate": flt(rate),
            "for_buying": 1,
            "for_selling": 1,
        }
    )
    doc.insert(ignore_permissions=True)
    return doc.name
