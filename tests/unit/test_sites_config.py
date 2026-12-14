from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from onramp_scraper.sites import SitesFile, load_sites

SITES_FILE = Path(__file__).parents[2] / "config" / "sites.yaml"


@pytest.fixture(scope="module")
def sites() -> dict[str, Any]:
    return load_sites(SITES_FILE)


def test_three_real_sites_cover_the_three_roles(sites: dict[str, Any]) -> None:
    roles = {site.role for site in sites.values() if site.role != "test"}
    assert roles == {"static", "javascript", "paginated"}


def test_only_the_javascript_site_uses_a_browser(sites: dict[str, Any]) -> None:
    browser_sites = [key for key, site in sites.items() if site.fetch_mode == "browser"]
    assert browser_sites == ["anichart"]


def test_ann_respects_crawl_delay(sites: dict[str, Any]) -> None:
    assert sites["ann"].requests_per_second <= 0.5  # Crawl-delay: 2


def test_the_browser_may_only_reach_anichart_and_its_data_api(sites: dict[str, Any]) -> None:
    assert sites["anichart"].browser_hosts == ["anichart.net", "graphql.anilist.co"]


def test_every_site_starts_from_the_four_franchises(sites: dict[str, Any]) -> None:
    seeds = {key: " ".join(str(s) for s in sites[key].seeds) for key in ("ann", "anisearch")}
    for anime_id in ("243", "836", "1825", "454"):  # Dragon Ball, One Piece, Naruto, Conan
        assert f"anime.php?id={anime_id}" in seeds["ann"]
    for slug in ("dragon-ball", "one-piece", "naruto", "meitantei-conan"):
        assert f",{slug}" in seeds["anisearch"]
    # AniChart has one page per season: the four franchises premiered in these.
    chart = {str(s) for s in sites["anichart"].seeds}
    for season in ("Winter-1986", "Fall-1999", "Fall-2002", "Winter-1996"):
        assert f"https://anichart.net/{season}" in chart
    assert len(chart) == 164  # every season from 1986 to 2026


@pytest.mark.parametrize(
    ("key", "url", "allowed"),
    [
        ("ann", "https://www.animenewsnetwork.com/encyclopedia/anime.php?id=836", True),
        (
            "ann",
            "https://www.animenewsnetwork.com/encyclopedia/manga.php?id=4",
            False,
        ),  # anime only
        ("ann", "https://www.animenewsnetwork.com/encyclopedia/people.php?id=1", False),
        ("ann", "https://www.animenewsnetwork.com/encyclopedia/anime.php?id=836&page=25", False),
        ("anichart", "https://anichart.net/Fall-1999", True),
        ("anichart", "https://anichart.net/airing", False),
        ("anichart", "https://anichart.net/archive", False),
        ("anisearch", "https://www.anisearch.com/anime/index/page-12", True),
        ("anisearch", "https://www.anisearch.com/anime/2227,one-piece", True),
        ("anisearch", "https://www.anisearch.com/anime/3733,summer", True),  # depth limits it
        ("anisearch", "https://www.anisearch.com/anime/2227,one-piece/screenshots", False),
        ("anisearch", "https://www.anisearch.com/anime/index/page-1/?page=2", False),
        ("anisearch", "https://www.anisearch.com/manga/1,one-piece", False),
        ("anisearch", "https://example.com/anime/index/page-12", False),
        ("testsite", "http://testsite:8000/items/42", True),
        ("testsite", "http://testsite:8000/private/secret", False),
    ],
)
def test_include_and_exclude_patterns(
    sites: dict[str, Any], key: str, url: str, allowed: bool
) -> None:
    assert sites[key].allows_path(url) is allowed


def test_every_seed_is_allowed_by_its_own_patterns(sites: dict[str, Any]) -> None:
    for site in sites.values():
        for seed in site.seeds:
            assert site.allows_path(str(seed)), f"{site.key}: seed {seed} is filtered out"


def _minimal_site(**overrides: Any) -> dict[str, Any]:
    site = {
        "key": "demo",
        "name": "Demo",
        "role": "static",
        "base_url": "https://demo.example/",
        "allowed_hosts": ["demo.example"],
        "fetch_mode": "http",
        "seeds": ["https://demo.example/"],
        "include": ["^/$"],
        "max_depth": 1,
        "max_pages": 10,
        "requests_per_second": 1,
    }
    site.update(overrides)
    return site


@pytest.mark.parametrize(
    "overrides",
    [
        {"seeds": ["https://other.example/"]},  # seed on a host we do not allow
        {"fetch_mode": "browser"},  # browser without a wait rule
        {"include": ["(unclosed"]},  # broken regex
        {"requests_per_second": 0},
        {"unknown_option": True},  # typo in a key
        {"depth_limits": {"(unclosed": 1}},  # broken regex in a depth limit
        {"depth_limits": {"^/x": -1}},  # negative depth
        {"index_fields": ["nope"]},  # indexes a field that is not defined
        {"follow": ["#relations >>> a"]},  # broken CSS selector
    ],
)
def test_invalid_site_is_rejected(overrides: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        SitesFile.model_validate({"sites": [_minimal_site(**overrides)]})


def test_duplicate_keys_are_rejected() -> None:
    with pytest.raises(ValidationError):
        SitesFile.model_validate({"sites": [_minimal_site(), _minimal_site()]})


@pytest.mark.parametrize(
    "field",
    [
        {"selector": "div", "key": ".k"},  # key without value
        {"selector": "div", "key": ".k", "value": ".v", "attr": "href"},
        {"selector": "div", "key": ".k", "value": ".v", "many": True},
        {"selector": ""},
    ],
)
def test_invalid_field_rule_is_rejected(field: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        SitesFile.model_validate({"sites": [_minimal_site(fields={"f": field})]})


def test_depth_limits_lower_the_depth_for_matching_urls() -> None:
    site = SitesFile.model_validate(
        {"sites": [_minimal_site(max_depth=10, depth_limits={"^/shows/": 2})]}
    ).sites[0]
    assert site.depth_limit("https://demo.example/shows/1") == 2
    assert site.depth_limit("https://demo.example/index/7") == 10
