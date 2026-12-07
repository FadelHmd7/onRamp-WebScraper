import pytest

from onramp_scraper.graph.identity import (
    anime_key,
    node_key,
    normalize,
    parse_season,
    split_title,
    studio_key,
)
from onramp_scraper.graph.ontology import Mention


@pytest.mark.parametrize(
    ("a", "b"),
    [
        ("Kōhei Tanaka", "Kouhei TANAKA"),
        ("Naruto Shippūden", "Naruto: Shippuuden"),
        ("HUNTER\N{MULTIPLICATION SIGN}HUNTER", "Hunter Hunter"),
        ("Fighting-Shounen", "fighting shonen"),
        ("Rock & Roll", "rock and roll"),
    ],
)
def test_normalize_folds_spelling_differences(a: str, b: str) -> None:
    assert normalize(a) == normalize(b)


@pytest.mark.parametrize(
    ("title", "expected"),
    [
        ("One Piece (TV 1999)", ("One Piece", "tv", 1999)),
        ("Dragon Ball Z (TV)", ("Dragon Ball Z", "tv", None)),
        ("Dragon Ball Z: Bio-Broly (movie 11)", ("Dragon Ball Z: Bio-Broly", "movie", None)),
        ("Naruto (OAV 2023)", ("Naruto", "ova", 2023)),
        ("One Piece (1999)", ("One Piece", None, 1999)),
        ("DB: The Magic Begins (live-action movie)", ("DB: The Magic Begins", "other", None)),
        ("Kid - SHARK & JEWEL - (movie)", ("Kid - SHARK & JEWEL -", "movie", None)),
        ("Lupin the Third (Part 2)", ("Lupin the Third (Part 2)", None, None)),
    ],
)  # fmt: skip
def test_split_title_reads_format_and_year_tags(
    title: str, expected: tuple[str, str | None, int | None]
) -> None:
    assert split_title(title) == expected


def test_anime_identity_is_title_and_year_across_sites() -> None:
    ann = anime_key("One Piece (TV 1999)", 1999)
    assert ann == anime_key("ONE PIECE", 1999) == anime_key("One Piece (1999)", None)
    assert ann == "one piece|1999"
    assert anime_key("One Piece", 2000) != ann
    assert anime_key("Dragon Ball", None) == "dragon ball|?"


@pytest.mark.parametrize(
    "names",
    [
        ("Studio Pierrot", "Pierrot Co., Ltd.", "Pierrot"),
        ("Toei Animation Co., Ltd.", "Toei Animation"),
        ("TMS Entertainment Co., Ltd.", "TMS Entertainment"),
        ("J.C.STAFF", "J.C.Staff"),
    ],
)
def test_studio_identity_ignores_legal_forms(names: tuple[str, ...]) -> None:
    assert len({studio_key(n) for n in names}) == 1


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Fall 1999", ("fall", 1999)),
        ("AniChart: Winter 1996 Seasonal Chart", ("winter", 1996)),
        ("Winter 1995/96", ("winter", 1996)),  # aniSearch's winter that starts 1996
        ("Winter 1999/2000", ("winter", 2000)),
        ("Autumn 2004", ("fall", 2004)),
        ("1999", None),
    ],
)
def test_parse_season(text: str, expected: tuple[str, int] | None) -> None:
    assert parse_season(text) == expected


def test_node_keys_per_type() -> None:
    assert node_key(Mention("Season", "Winter 1995/96")) == "1996-winter"
    assert node_key(Mention("Season", "someday")) is None
    assert node_key(Mention("Franchise", "One Piece (manga)")) == "one piece"
    assert node_key(Mention("Person", "Eiichirō Oda")) == "eiichiro oda"
    assert node_key(Mention("Anime", "  ")) is None
