import calendar
import re
from datetime import date, timedelta

ALIASES = {
    "TCS": ("tcs", "tata consultancy", "tata consultancy services"),
    "TMPV": ("tmpv", "tata motors passenger vehicles"),
    "TMCV": ("tmcv", "tata motors commercial vehicles"),
    "INFY": ("infosys", "infy"),
    "RELIANCE": ("reliance",),
    "HDFCBANK": ("hdfc bank", "hdfcbank"),
    "ICICIBANK": ("icici bank", "icicibank"),
    "ITC": ("itc",),
}

TATA_MOTORS_PATTERN = re.compile(
    r"\b(?:tata motors(?: limited)?|tatamotors)\b", re.IGNORECASE
)
TATA_MOTORS_LISTING_PATTERN = re.compile(
    r"\b(?:tmpv|tmcv|tata motors passenger vehicles|"
    r"tata motors commercial vehicles)\b",
    re.IGNORECASE,
)
MARKET_OUTPERFORMANCE_PATTERN = re.compile(
    r"\b(?:outperform\w*|beat\w*|outpac\w*|better than|ahead of)\b",
    re.IGNORECASE,
)
MARKET_UNIVERSE_PATTERN = re.compile(
    r"\b(?:stocks|shares|equities|companies)\b",
    re.IGNORECASE,
)
BENCHMARK_PATTERN = re.compile(r"\b(?:nifty|benchmark|index)\b", re.IGNORECASE)
MARKET_BREADTH_PATTERN = re.compile(
    r"\b(?:market breadth|breadth|advances?|declines?|advancers?|decliners?|"
    r"advance[- /]decline(?: ratio)?|a/?d ratio|market sentiment|sentiment|"
    r"market mood|risk[- ]on|risk[- ]off)\b",
    re.IGNORECASE,
)
UNUSUAL_VOLUME_PATTERN = re.compile(
    r"\b(?:unusual|abnormal|exceptional|spik(?:e|es|ed|ing)|surge|surging|"
    r"high)\b.{0,32}\b(?:trading\s+)?volume\b|"
    r"\b(?:trading\s+)?volume\b.{0,32}\b"
    r"(?:unusual|abnormal|exceptional|activity|spik(?:e|es|ed|ing)|surge|surging)\b",
    re.IGNORECASE,
)
MARKET_PERFORMANCE_PATTERN = re.compile(
    r"\b(?:market\s+(?:wide\s+)?(?:performance|overview)|"
    r"nifty(?:\s+50)?\s+(?:performance|returns?|overview)|"
    r"(?:performance|returns?)\s+of\s+(?:the\s+)?(?:nifty|market))\b",
    re.IGNORECASE,
)
WEEK_HIGH_PATTERN = re.compile(
    r"\b52\s*[- ]?\s*week(?:s)?[- ]*(?:highs?|high[- ](?:level|price))\b",
    re.IGNORECASE,
)
TURNOVER_PATTERN = re.compile(
    r"\b(?:turnover|traded\s+value|value\s+traded|trading\s+value)\b",
    re.IGNORECASE,
)
INVESTMENT_ADVICE_PATTERN = re.compile(
    r"\b(?:worth|best|good|safe)\b.{0,40}\b(?:invest\w*|buy\w*|purchase\w*)\b|"
    r"\b(?:recommend\w*|suggest\w*|advise\w*|should)\b.{0,40}\b"
    r"(?:stocks?|shares?|equities|securities|invest\w*|buy\w*)\b|"
    r"\b(?:stocks?|shares?|equities|securities)\b.{0,40}\b"
    r"(?:worth investing|to invest|to buy|to purchase)\b",
    re.IGNORECASE,
)
PERIOD_PATTERN = re.compile(
    r"\b(?:last|past|previous)\s+(\d+)\s*(day|week|month|year)s?\b",
    re.IGNORECASE,
)
MONTH_YEAR_PATTERN = re.compile(
    r"\b(jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|jun(?:e)?|"
    r"jul(?:y)?|aug(?:ust)?|sep(?:tember)?|oct(?:ober)?|nov(?:ember)?|"
    r"dec(?:ember)?)\.?\s+(20\d{2})\b",
    re.IGNORECASE,
)
GOVERNANCE_TERMS = (
    "governance",
    "fraud",
    "scam",
    "misconduct",
    "whistleblower",
    "related party",
    "related-party",
    "insider trading",
    "director",
    "board of directors",
    "auditor",
    "audit qualification",
    "compliance breach",
    "non-compliance",
    "noncompliance",
    "regulatory violation",
    "shareholder complaint",
    "accounting irregularity",
    "corruption",
    "bribery",
)


def parse_query(query, explicit_symbols=None):
    symbols = [
        symbol.strip().upper()
        for symbol in (explicit_symbols or [])
        if symbol.strip()
    ]

    if explicit_symbols is None:
        if (
            TATA_MOTORS_PATTERN.search(query)
            and not TATA_MOTORS_LISTING_PATTERN.search(query)
        ):
            symbols.extend(("TMPV", "TMCV"))

        for symbol, aliases in ALIASES.items():
            if symbol not in symbols and any(
                re.search(rf"\b{re.escape(alias)}\b", query, re.IGNORECASE)
                for alias in aliases
            ):
                symbols.append(symbol)

    normalized_query = query.lower()
    return {
        "symbols": symbols,
        "moving_averages": any(
            phrase in normalized_query
            for phrase in ("moving average", "sma", "average")
        ),
        "volume": any(
            phrase in normalized_query for phrase in ("volume", "traded quantity")
        ),
        "comparison": (
            any(
                phrase in normalized_query
                for phrase in ("compare", "comparison", "versus", " vs ")
            )
            or len(symbols) > 1
        ),
        "historical": any(
            phrase in normalized_query
            for phrase in ("historical", "history", "performance", "analyse", "analyze", "trend")
        ),
        "governance": any(term in normalized_query for term in GOVERNANCE_TERMS),
        "benchmark_screen": bool(
            MARKET_OUTPERFORMANCE_PATTERN.search(query)
            and MARKET_UNIVERSE_PATTERN.search(query)
            and BENCHMARK_PATTERN.search(query)
        ),
        "market_breadth": bool(MARKET_BREADTH_PATTERN.search(query)),
        "unusual_volume": bool(UNUSUAL_VOLUME_PATTERN.search(query)),
        "market_performance": bool(MARKET_PERFORMANCE_PATTERN.search(query)),
        "near_52_week_high": bool(WEEK_HIGH_PATTERN.search(query)),
        "turnover_screen": bool(TURNOVER_PATTERN.search(query)),
        "investment_advice": bool(INVESTMENT_ADVICE_PATTERN.search(query)),
    }


def parse_turnover_date_range(query, as_of=None):
    as_of=as_of or date.today()
    month_match=MONTH_YEAR_PATTERN.search(query)
    if month_match:
        month_name=month_match.group(1).rstrip(".").casefold()
        year=int(month_match.group(2))
        month_number=next(
            month for month in range(1,13)
            if calendar.month_name[month].casefold().startswith(month_name)
            or calendar.month_abbr[month].casefold()==month_name
        )
        start=date(year,month_number,1)
        month_end=date(year,month_number,calendar.monthrange(year,month_number)[1])
        return start,min(month_end,as_of)

    if re.search(r"\b(?:last|previous)\s+month\b",query,re.IGNORECASE):
        first_of_this_month=as_of.replace(day=1)
        month_end=first_of_this_month-timedelta(days=1)
        return month_end.replace(day=1),month_end
    if re.search(r"\b(?:this\s+month|month[- ]to[- ]date|mtd)\b",query,re.IGNORECASE):
        return as_of.replace(day=1),as_of

    period=PERIOD_PATTERN.search(query)
    if period:
        amount=int(period.group(1))
        unit=period.group(2).casefold()
        days=amount*365 if unit=="year" else (
            amount*30 if unit=="month" else
            amount*7 if unit=="week" else amount
        )
        return as_of-timedelta(days=days-1),as_of
    return as_of,as_of


def parse_period_months(query, default_days):
    match = PERIOD_PATTERN.search(query)
    if not match:
        return max(1, (default_days + 14) // 30)

    amount = int(match.group(1))
    unit = match.group(2).lower()
    if unit == "year":
        return amount * 12
    if unit == "month":
        return amount
    days = amount * 7 if unit == "week" else amount
    return max(1, (days + 29) // 30)
