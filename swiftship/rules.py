import re
from datetime import datetime, timedelta, timezone
from decimal import ROUND_HALF_UP, Decimal
from math import ceil

# when the exports were taken, late and stalled are measured from here
AS_OF = datetime(2026, 12, 28, 18, 0, tzinfo=timezone.utc)

CARRIERS = {
    "NLN": "Northline Freight",
    "BLH": "BlueHaul",
    "KEX": "Kestrel Express",
    "MRC": "Meridian Cargo",
}
TIERS = ("Enterprise", "Standard")
STATUSES = ("PickedUp", "InTransit", "Delayed", "OutForDelivery", "Delivered")

# not in the brief, SwiftShip has to confirm these
PENALTY_PER_DAY = {"Enterprise": Decimal("0.05"), "Standard": Decimal("0.02")}
PENALTY_CAP = {"Enterprise": Decimal("0.25"), "Standard": Decimal("0.10")}
TOLERANCE_CENTS = 200
TOLERANCE_SHARE = Decimal("0.02")
USD_PER_UNIT = {"USD": Decimal("1"), "EUR": Decimal("1.08"), "GBP": Decimal("1.27")}
MAX_AMOUNT = 1_000_000

STALLED_AFTER = timedelta(hours=48)


def round_cents(value):
    return int(Decimal(value).quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def tolerance(contract_cents):
    return max(TOLERANCE_CENTS, round_cents(contract_cents * TOLERANCE_SHARE))


def days_late(deadline, moment):
    # part of a day counts as a full day
    return max(0, ceil((moment - deadline) / timedelta(days=1)))


def penalty_cap(value_cents, tier):
    return round_cents(value_cents * PENALTY_CAP[tier])


def penalty(value_cents, tier, days):
    return min(round_cents(value_cents * PENALTY_PER_DAY[tier] * days), penalty_cap(value_cents, tier))


def plural(n, word):
    return f"{n} {word}" if n == 1 else f"{n} {word}s"


def usd(cents):
    return f"${cents / 100:,.2f}"


def plain(status):
    # OutForDelivery -> out for delivery
    return re.sub("(?<=[a-z])(?=[A-Z])", " ", status).lower()
