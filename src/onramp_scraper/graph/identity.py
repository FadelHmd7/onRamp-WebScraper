"""Identity rules (graph/ontology.md): normalized names and node keys.

Two mentions with the same ``node_key`` are the same node. The looser rules
of entity resolution (graph/resolve.py) build on the helpers here.
"""

import re
import unicodedata

from onramp_scraper.graph.ontology import Mention

_LONG_VOWELS = (("ou", "o"), ("oo", "o"), ("uu", "u"))
_NOT_WORD = re.compile(r"[\W_]+", re.UNICODE)


def normalize(text: str) -> str:
    """NFKC, lower case, accents and long vowels folded, punctuation to spaces.

    "Kōhei Tanaka", "Kouhei Tanaka" and "Kohei TANAKA" all give "kohei tanaka".
    """
    text = unicodedata.normalize("NFKC", text).casefold().replace("&", " and ")
    decomposed = unicodedata.normalize("NFKD", text)
    text = "".join(c for c in decomposed if not unicodedata.combining(c))
    for long, short in _LONG_VOWELS:
        text = text.replace(long, short)
    return _NOT_WORD.sub(" ", text).strip()


# A trailing tag that says what kind of work a title is, or its year:
# "(TV)", "(TV 1999)", "(movie 12)", "(OAV 2023)", "(live-action movie)", "(2010)".
_TAG = re.compile(
    r"\s*\((?P<tag>(?:live-action |TV |web )?"
    r"(?:TV|movies?|OAV|OVA|ONA|specials?|web|pilot|music video|series|manga|"
    r"light novel|novel)(?: \d{1,3})?(?: \d{4})?|\d{4})\)\s*$",
    re.IGNORECASE,
)
_TAG_YEAR = re.compile(r"(\d{4})$")
_FORMATS = {
    "tv": "tv",
    "movie": "movie",
    "movies": "movie",
    "oav": "ova",
    "ova": "ova",
    "ona": "web",
    "web": "web",
    "special": "special",
    "specials": "special",
}


def split_title(title: str) -> tuple[str, str | None, int | None]:
    """A title without its tags, plus the format and year they gave, if any.

    "One Piece (TV 1999)" -> ("One Piece", "tv", 1999); "Naruto (2002)" ->
    ("Naruto", None, 2002); "Dragon Ball Z: Bio-Broly (movie 11)" -> (..., "movie", None).
    """
    fmt: str | None = None
    year: int | None = None
    while match := _TAG.search(title):
        tag = match.group("tag")
        if found := _TAG_YEAR.search(tag):
            year = year or int(found.group(1))
        words = tag.lower().split()
        kind = next((w for w in words if w in _FORMATS), None)
        if kind and fmt is None:
            fmt = "other" if words[0] == "live-action" else _FORMATS[kind]
        elif words[0] in ("manga", "novel", "light") and fmt is None:
            fmt = None  # the source work's medium, not the anime's
        title = title[: match.start()]
    return title.strip(), fmt, year


# Legal forms and the word "studio" carry no identity: "Studio Pierrot",
# "Pierrot Co., Ltd." and "Pierrot" are one studio.
_STUDIO_NOISE = re.compile(
    r"\b(co|ltd|inc|llc|corp|corporation|company|kk|k k|gmbh|limited|studios?)\b"
)


def studio_key(name: str) -> str:
    core = _STUDIO_NOISE.sub(" ", normalize(name))
    return " ".join(core.split()) or normalize(name)


SEASONS = ("winter", "spring", "summer", "fall")
_SEASON = re.compile(r"\b(winter|spring|summer|fall|autumn)\s+(\d{4})(?:\s*/\s*(\d{2,4}))?", re.I)


def parse_season(text: str) -> tuple[str, int] | None:
    """("fall", 1999) from "Fall 1999". aniSearch's "Winter 1995/96" is the
    winter that starts the year 1996, which AniChart calls "Winter 1996"."""
    match = _SEASON.search(text)
    if match is None:
        return None
    season = match.group(1).lower().replace("autumn", "fall")
    year = int(match.group(2))
    if match.group(3) and season == "winter":
        tail = match.group(3)
        year = int(str(year)[: 4 - len(tail)] + tail)
    return season, year


def season_name(season: str, year: int) -> str:
    return f"{season.capitalize()} {year}"


def anime_key(title: str, year: int | None, fmt: str | None = None) -> str:
    """``title|year``. Without a year, ``title|?``, or ``title|?:movie`` when the
    format is known: "Sequel to ONE PIECE (Movie)" must not join the TV series."""
    core, tag_format, tag_year = split_title(title)
    year = year or tag_year
    if year:
        return f"{normalize(core)}|{year}"
    fmt = fmt or tag_format
    return f"{normalize(core)}|?" + (f":{fmt}" if fmt else "")


def key_parts(key: str) -> tuple[str, int | None, str | None]:
    """An Anime key's title, year and (for a year-less key) format."""
    title, rest = key.rsplit("|", 1)
    if rest.startswith("?"):
        return title, None, rest[2:] or None
    return title, int(rest), None


def formats_compatible(a: str | None, b: str | None) -> bool:
    return a is None or b is None or a == b


def node_key(mention: Mention) -> str | None:
    """The identity rule's key for a mention; None if it has no usable name."""
    name = mention.name.strip()
    key: str | None
    match mention.type:
        case "Anime":
            key = anime_key(name, mention.year, mention.format)
            if key.startswith("|"):
                return None
        case "Franchise":
            key = normalize(split_title(name)[0])
        case "Studio":
            key = studio_key(name)
        case "Season":
            parsed = parse_season(name)
            key = f"{parsed[1]}-{parsed[0]}" if parsed else None
        case _:  # Person, Genre
            key = normalize(name)
    return key or None


def display_name(mention: Mention) -> str:
    if mention.type == "Season" and (parsed := parse_season(mention.name)):
        return season_name(parsed[0], parsed[1])
    return " ".join(mention.name.split())
