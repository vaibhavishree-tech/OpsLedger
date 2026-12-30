"""Money is stored as whole paise (100 paise = 1 rupee), never as a float."""
from decimal import Decimal


def to_paise(rupees: str) -> int:
    """Turn a rupee string such as "999.99" into 99999 paise."""
    paise = Decimal(rupees) * 100
    if paise != paise.to_integral_value():
        raise ValueError(f"{rupees} has more than 2 decimal places")
    return int(paise)


def format_rupees(paise: int) -> str:
    """Turn 99999 paise into "₹999.99"."""
    sign = "-" if paise < 0 else ""
    return f"{sign}₹{Decimal(abs(paise)) / 100:,.2f}"
