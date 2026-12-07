"""Graph facts read from what Phase 1 already extracted, with no LLM (G3).

Each site's fields (config/sites.yaml) and, for AniChart, each show card's
blocks, become ``Fact`` values with the field they came from as evidence.
The same version always gives the same facts, so building twice changes
nothing.
"""

import re
from collections.abc import Iterator, Mapping, Sequence
from typing import Any

from onramp_scraper.graph.identity import parse_season, season_name, split_title
from onramp_scraper.graph.ontology import Extraction, Fact, Mention, NodeFact, Origin

# ANN credits whose person created the original work.
CREATOR_ROLES = frozenset(
    {"original creator", "original manga", "original story", "original work", "original concept"}
)


def selector_facts(
    site_key: str, title: str, blocks: Sequence[Mapping[str, Any]], fields: Mapping[str, Any]
) -> Extraction:
    match site_key:
        case "ann":
            return ann_facts(title, blocks, fields)
        case "anisearch":
            return anisearch_facts(title, fields)
        case "anichart":
            return anichart_facts(blocks, fields)
    return Extraction()


# ------------------------------------------------------------------ ANN

_LANGUAGE_TAG = re.compile(r"\s*\((?:[^()]|\([^()]*\))*\)\s*$")  # "(German)", "(Chinese (Taiwan))"
_ADAPTED = re.compile(
    r"adapted from (?P<work>[^\[\]\n]+?) \((?:manga|novel|light novel|game|video game|"
    r"web manga|picture book|tv drama|anime|book)\)",
    re.IGNORECASE,
)


def ann_facts(
    title: str, blocks: Sequence[Mapping[str, Any]], fields: Mapping[str, Any]
) -> Extraction:
    _, fmt, tag_year = split_title(title)
    year = _year(fields.get("first_aired")) or tag_year
    titles = fields.get("alternative_titles") or []
    aliases = tuple(a for a in (_LANGUAGE_TAG.sub("", t).strip() for t in titles) if a)
    work = Mention("Anime", title, year=year, format=fmt, aliases=aliases)
    out = Extraction(nodes=[NodeFact(work, Origin(title, field="title"))])
    staff: Mapping[str, str] = fields.get("staff") or {}
    for role, person in staff.items():
        if role and person:
            origin = Origin(f"{role}: {person}", field="staff")
            out.add(Fact("WORKED_ON", Mention("Person", person), work, origin, qualifier=role))
    for name in [*(fields.get("genres") or []), *(fields.get("themes") or [])]:
        field = "genres" if name in (fields.get("genres") or []) else "themes"
        out.add(Fact("HAS_GENRE", work, Mention("Genre", name), Origin(name, field=field)))
    text = "\n".join(_block_text(b) for b in blocks)
    if found := _ADAPTED.search(text):
        franchise = Mention("Franchise", found.group("work").strip())
        out.add(Fact("PART_OF", work, franchise, Origin(found.group(0), field="adapted_from")))
        for role, person in staff.items():
            if role.casefold() in CREATOR_ROLES and person:
                origin = Origin(f"{role}: {person}", field="staff")
                out.add(Fact("CREATED", Mention("Person", person), franchise, origin))
    return out


# ------------------------------------------------------------------ aniSearch

ANISEARCH_FORMATS = {
    "TV-Series": "tv",
    "Movie": "movie",
    "OVA": "ova",
    "TV-Special": "special",
    "Web": "web",
}


def anisearch_facts(title: str, fields: Mapping[str, Any]) -> Extraction:
    if fields.get("type") is None:  # an index page, not a show page
        return Extraction()
    _, _, tag_year = split_title(title)
    year = _year(fields.get("published")) or tag_year
    fmt = ANISEARCH_FORMATS.get(str(fields["type"]).strip(), "other")
    work = Mention("Anime", title, year=year, format=fmt)
    out = Extraction(nodes=[NodeFact(work, Origin(title, field="title"))])
    if studio := fields.get("studio"):
        out.add(
            Fact("PRODUCED_BY", work, Mention("Studio", studio), Origin(studio, field="studio"))
        )
    if (season := fields.get("season")) and parse_season(season):
        out.add(Fact("AIRED_IN", work, Mention("Season", season), Origin(season, field="season")))
    for field in ("main_genres", "genres"):
        for name in fields.get(field) or []:
            out.add(Fact("HAS_GENRE", work, Mention("Genre", name), Origin(name, field=field)))
    return out


# ------------------------------------------------------------------ AniChart

# AniList's fixed genre list: the card's genre lines are these.
ANILIST_GENRES = frozenset(
    {
        "Action", "Adventure", "Comedy", "Drama", "Ecchi", "Fantasy", "Hentai", "Horror",
        "Mahou Shoujo", "Mecha", "Music", "Mystery", "Psychological", "Romance", "Sci-Fi",
        "Slice of Life", "Sports", "Supernatural", "Thriller",
    }
)  # fmt: skip
ANICHART_SECTIONS = {
    "TV": "tv",
    "TV Short": "tv",
    "Movie": "movie",
    "OVA / ONA / Special": "ova",
    "Music": "other",
}
LEFTOVERS = "Leftovers"  # shows still airing from an earlier season: not AIRED_IN this one
_NOT_STUDIO = re.compile(
    r"aired on|airing|^\d+ episodes?\b|^ep \d|^source •|^(sequel|prequel) to |^\d+%$", re.I
)
_DATE = re.compile(
    r"^(?:(?:January|February|March|April|May|June|July|August|September|October|November|"
    r"December)(?: \d{1,2},)? )?(\d{4})$"
)
_RELATION = re.compile(r"^(Sequel|Prequel) to (.+)$")


def anichart_facts(blocks: Sequence[Mapping[str, Any]], fields: Mapping[str, Any]) -> Extraction:
    page_season = parse_season(str(fields.get("season") or ""))
    out = Extraction()
    for section, show, lines in _cards(blocks):
        fmt = ANICHART_SECTIONS.get(section)
        dates = [int(m.group(1)) for m in map(_DATE.match, lines) if m]
        year = dates[0] if dates else (page_season[1] if page_season else None)
        work = Mention("Anime", show, year=year, format=fmt)
        out.nodes.append(NodeFact(work, Origin(show, field="shows")))
        if lines and not _NOT_STUDIO.search(lines[0]) and lines[0] not in ANILIST_GENRES:
            studio = Mention("Studio", lines[0])
            out.add(Fact("PRODUCED_BY", work, studio, Origin(lines[0], field="studios")))
        if page_season and section != LEFTOVERS:
            name = season_name(*page_season)
            out.add(Fact("AIRED_IN", work, Mention("Season", name), Origin(name, field="season")))
        for line in lines:
            if line in ANILIST_GENRES:
                genre = Mention("Genre", line)
                out.add(Fact("HAS_GENRE", work, genre, Origin(line, field="genres")))
            elif rel := _RELATION.match(line):
                other = Mention("Anime", rel.group(2).strip())
                origin = Origin(line, field="card")
                if rel.group(1) == "Sequel":  # this show is the sequel of the other
                    out.add(Fact("RELATED_TO", other, work, origin, qualifier="sequel"))
                else:  # this show is the prequel of the other
                    out.add(Fact("RELATED_TO", work, other, origin, qualifier="sequel"))
    return out


def _cards(blocks: Sequence[Mapping[str, Any]]) -> Iterator[tuple[str, str, list[str]]]:
    """(section, show title, the card's lines) for each show card."""
    section = ""
    show: str | None = None
    lines: list[str] = []
    for block in blocks:
        text = str(block.get("text", "")).strip()
        if block.get("type") == "heading":
            if show is not None:
                yield section, show, lines
                show = None
            if block.get("level") == 2:
                section = text
            elif block.get("level") == 3 and text:
                show, lines = text, []
        elif show is not None and text:
            lines.append(text)
    if show is not None:
        yield section, show, lines


def _block_text(block: Mapping[str, Any]) -> str:
    """A block's text; a list block keeps its items (ANN's related-anime list is one)."""
    if block.get("type") == "list":
        return "\n".join(str(item) for item in block.get("items") or [])
    return str(block.get("text", ""))


def _year(value: Any) -> int | None:
    found = re.search(r"\b(\d{4})\b", str(value or ""))
    return int(found.group(1)) if found else None
