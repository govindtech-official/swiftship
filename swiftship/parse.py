import re
from datetime import datetime, timezone
from decimal import Decimal

from .rules import AS_OF, CARRIERS, MAX_AMOUNT, STATUSES, TIERS, USD_PER_UNIT

DATE_FORMATS = ("%Y-%m-%d", "%m/%d/%Y", "%d-%b-%Y", "%d %b %Y")
SYMBOLS = {"$": "USD", "€": "EUR", "£": "GBP"}


class Unreadable(Exception):
    pass


def text(row, field):
    value = row.get(field)
    value = "" if value is None else str(value).strip()
    if not value:
        raise Unreadable(f"{field} is missing")
    return value


def order_id(row):
    value = text(row, "order_id").upper()
    if not re.fullmatch(r"ORD-\d+", value):
        raise Unreadable(f"order_id '{value}' is not in the form ORD-1234")
    return value


def date(row, field):
    value = text(row, field)
    for pattern in DATE_FORMATS:
        try:
            day = datetime.strptime(value, pattern).date()
        except ValueError:
            continue
        # 1900-01-01 and 9999-12-31 usually mean "no date"
        if abs((day - AS_OF.date()).days) > 730:
            raise Unreadable(f"{field} '{value}' is more than two years from the export date")
        return day
    if re.fullmatch(r"\d{1,2}/\d{1,2}/\d{4}", value):
        raise Unreadable(f"{field} '{value}' is not a valid month/day/year date")
    raise Unreadable(f"{field} '{value}' is not a known date format")


def timestamp(row, field):
    value = text(row, field)
    try:
        if re.fullmatch(r"\d{10}", value):
            moment = datetime.fromtimestamp(int(value), timezone.utc)
        elif ":" in value:
            moment = datetime.fromisoformat(value)
        else:
            raise ValueError
        if moment.tzinfo is None:
            moment = moment.replace(tzinfo=timezone.utc)
        moment = moment.astimezone(timezone.utc)
    except (ValueError, OverflowError):
        raise Unreadable(f"{field} '{value}' is not a known time format") from None
    if moment > AS_OF:
        raise Unreadable(f"{field} '{value}' is later than the time of the export")
    return moment


def amount(row, field, currency="USD"):
    value = text(row, field)
    symbol, number = re.fullmatch(r"(USD|EUR|GBP|[$€£])?\s*(.*)", value, re.S).groups()
    if symbol and SYMBOLS.get(symbol, symbol) != currency:
        raise Unreadable(f"{field} '{value}' is not in {currency}")
    if re.fullmatch(r"\d{1,3}(,\d{3})+(\.\d+)?", number):  # 1,240.50
        number = number.replace(",", "")
    elif re.fullmatch(r"(\d+|\d{1,3}(\.\d{3})+),\d{2}", number):  # 1.240,50
        number = number.replace(".", "").replace(",", ".")
    elif re.fullmatch(r"\d{1,3}\.\d{3}", number):
        raise Unreadable(f"{field} '{value}' could be thousands or decimals")
    if not re.fullmatch(r"\d+(\.\d+)?", number) or Decimal(number) == 0:
        raise Unreadable(f"{field} '{value}' is not an amount above zero")
    if Decimal(number) > MAX_AMOUNT:
        raise Unreadable(f"{field} '{value}' is above the limit of {MAX_AMOUNT:,}")
    return Decimal(number)


def currency(row):
    value = text(row, "currency").upper()
    if value not in USD_PER_UNIT:
        raise Unreadable(f"currency '{value}' has no agreed exchange rate")
    return value


def tier(row):
    value = text(row, "customer_tier").title()
    if value not in TIERS:
        raise Unreadable(f"customer_tier '{value}' is not Enterprise or Standard")
    return value


def status(row):
    value = text(row, "status")
    if value not in STATUSES:
        raise Unreadable(f"status '{value}' is not a known tracking status")
    return value


def carrier(row):
    value = str(row.get("carrier_code") or "").strip().upper()
    if value and value not in CARRIERS:
        raise Unreadable(f"carrier_code '{value}' is not a known carrier")
    # a missing one is fine here, reconcile.py tries to fill it
    return value or None
