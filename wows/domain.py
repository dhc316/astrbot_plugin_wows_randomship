"""Input parsing and immutable ship selection rules."""

import re
from dataclasses import dataclass, field
from urllib.parse import parse_qs, unquote, urlsplit

from .constants import (
    NATION_ALIASES,
    NATION_CODE_ALIASES,
    NATION_LABELS,
    SOURCE_ALIASES,
    TIER_ALIASES,
    TYPE_ALIASES,
    TYPE_LABELS,
)


class UserError(Exception):
    """An expected error whose message can be shown to a player."""


@dataclass
class Query:
    tiers: set[int] = field(default_factory=set)
    types: set[str] = field(default_factory=set)
    nations: set[str] = field(default_factory=set)
    source: str = "auto"

    def describe(self) -> str:
        """Return a compact description of the active filters."""
        parts = []
        if self.tiers:
            parts.append("/".join(map(str, sorted(self.tiers))) + "级")
        if self.types:
            parts.append("、".join(TYPE_LABELS[t] for t in sorted(self.types)))
        if self.nations:
            parts.append("、".join(NATION_LABELS[n] for n in sorted(self.nations)))
        return " · ".join(parts) or "不限条件"


def parse_query(text: str) -> Query:
    """Parse unions within groups and intersections between groups.

    Args:
        text: User supplied filters without the command name.

    Returns:
        A normalized query.

    Raises:
        UserError: An unknown or contradictory filter was supplied.
    """
    text = re.sub(r"\bunited\s+kingdom\b", "uk", text, flags=re.I)
    text = re.sub(r"\s*([-~—到至])\s*", r"\1", text)
    query = Query()
    unknown = []
    sources = set()
    for token in filter(None, re.split(r"[\s,，、+/|]+", text.lower())):
        if token in SOURCE_ALIASES:
            sources.add(SOURCE_ALIASES[token])
        elif token in TIER_ALIASES:
            query.tiers.add(TIER_ALIASES[token])
        elif token in TYPE_ALIASES:
            query.types.add(TYPE_ALIASES[token])
        elif token in NATION_ALIASES:
            query.nations.add(NATION_ALIASES[token])
        else:
            ends = re.split(r"[-~—到至]", token)
            if len(ends) == 2 and all(end in TIER_ALIASES for end in ends):
                low, high = sorted(TIER_ALIASES[end] for end in ends)
                query.tiers.update(range(low, high + 1))
            else:
                unknown.append(token)
    if unknown:
        raise UserError(
            "不认识的条件：" + "、".join(unknown) + "。发送 /随机战舰 帮助 查看用法。"
        )
    if len(sources) > 1:
        raise UserError("“我的”和“全部”请选择一种船池来源。")
    if sources:
        query.source = sources.pop()
    return query


def filter_ships(ships: list[dict], query: Query) -> list[dict]:
    """Return ships matching every populated filter group."""
    return [
        ship
        for ship in ships
        if (not query.tiers or ship.get("tier") in query.tiers)
        and (not query.types or ship.get("type") in query.types)
        and (not query.nations or ship.get("nation") in query.nations)
    ]


def normalize_ship(ship: dict) -> dict:
    """Normalize a stored or remote ship without mutating the input."""
    result = dict(ship)
    nation = str(result.get("nation") or "").lower()
    result["nation"] = NATION_CODE_ALIASES.get(nation, nation)
    if result.get("tier") is not None:
        try:
            result["tier"] = int(result["tier"])
        except (TypeError, ValueError):
            result["tier"] = None
    return result


def oauth_params(text: str) -> dict:
    """Extract credentials from an explicit manual verification input.

    Args:
        text: A callback URL, query string, or hexadecimal token.

    Returns:
        Recognized fields only; URL hosts are never fetched.
    """
    text = text.strip().strip("<>\"'")
    text = text.replace("&amp;", "&").replace("\\u0026", "&")
    parts = urlsplit(text) if "://" in text else None
    query = parts.query if parts else text.lstrip("?")
    values = parse_qs(query)
    result = {
        key: values[key][0]
        for key in (
            "access_token",
            "account_id",
            "nickname",
            "expires_at",
            "status",
            "state",
        )
        if values.get(key)
    }
    if parts:
        segments = [unquote(segment) for segment in parts.path.split("/") if segment]
        if "callback" in segments:
            index = segments.index("callback")
            if len(segments) > index + 2:
                result["state"] = segments[index + 2]
    if not result.get("access_token") and re.fullmatch(r"[a-fA-F0-9]{32}", text):
        result["access_token"] = text
    return result
