"""Application-authored chat replies and public API messages."""

import json
from importlib.resources import files

DEFAULT_LOCALE = "en"
_MESSAGES: dict[str, str] = json.loads(
    files("flowshield").joinpath("locales", f"{DEFAULT_LOCALE}.json").read_text(encoding="utf-8")
)


def t(key: str, **values: object) -> str:
    return _MESSAGES[key].format_map(values)


def trade_label(code: str) -> str:
    """Show the original ledger identifier when a newer feed supplies an unknown code."""
    return _MESSAGES.get(f"trade.{code}", code)
