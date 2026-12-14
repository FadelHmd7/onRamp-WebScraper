"""Per-site crawl configuration, loaded from ``config/sites.yaml``.

Validation happens once, at startup: a bad pattern or a seed on the wrong
host stops the container with a clear message instead of failing mid-crawl.
"""

import re
from pathlib import Path
from typing import Literal, Self
from urllib.parse import urlsplit

import yaml
from pydantic import BaseModel, ConfigDict, Field, HttpUrl, field_validator, model_validator

from onramp_scraper.config import get_settings


class FieldRule(BaseModel):
    """How to pull one site-specific value out of a page with CSS selectors.

    - ``selector`` alone: the text of the first match.
    - ``attr``: an attribute of the first match instead of its text.
    - ``many``: every match, as a list (for example several authors).
    - ``key`` + ``value``: every match becomes one pair, read from these two
      sub-selectors, and the field is a dictionary (for example an infobox
      of "First publication date: 1813" rows).
    - ``pattern``: a regex applied to the text; its first group (or the whole
      match) is kept, for example ``"\\((\\d+) available\\)"``.
    - ``type``: ``int`` or ``float``, for single values only. Lists and pairs
      stay text.

    Extraction itself is in ``processing/fields.py``.
    """

    model_config = ConfigDict(extra="forbid")

    selector: str = Field(min_length=1)
    attr: str | None = None
    many: bool = False
    key: str | None = None
    value: str | None = None
    pattern: str | None = None
    type: Literal["text", "int", "float"] = "text"

    @field_validator("pattern")
    @classmethod
    def pattern_compiles(cls, pattern: str | None) -> str | None:
        if pattern is None:
            return None
        try:
            groups = re.compile(pattern).groups
        except re.error as exc:
            raise ValueError(f"invalid regex {pattern!r}: {exc}") from exc
        if groups > 1:
            raise ValueError(f"pattern {pattern!r} has {groups} groups; use at most one")
        return pattern

    @model_validator(mode="after")
    def check_mode(self) -> Self:
        if (self.key is None) != (self.value is None):
            raise ValueError("key and value must be given together")
        if self.key is not None and (self.attr is not None or self.many):
            raise ValueError("key/value pairs cannot be combined with attr or many")
        if self.type != "text" and (self.many or self.key is not None):
            raise ValueError("type applies to single values; lists and pairs stay text")
        return self


class CoverRule(BaseModel):
    """Where a page's cover image is: an attribute of the first CSS match.

    Stored on the page row, not in its versioned content, so it never makes a
    new version. Extraction is ``processing/fields.py:extract_cover``.
    """

    model_config = ConfigDict(extra="forbid")

    selector: str = Field(min_length=1)
    attr: str = "src"


class SiteConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    key: str = Field(pattern=r"^[a-z0-9-]+$")
    name: str
    role: Literal["static", "javascript", "paginated", "test"]
    base_url: HttpUrl
    allowed_hosts: list[str] = Field(min_length=1)
    fetch_mode: Literal["http", "browser"]
    browser_wait_until: Literal["load", "domcontentloaded", "networkidle"] = "load"
    browser_wait_for: str | None = None
    # Then wait until the page has not changed for this long (apps that fill in
    # sections one after another). 0: do not wait. See crawler/browser.py.
    browser_settle_ms: int = Field(default=0, ge=0, le=10_000)
    # The only hosts the rendered page may contact (the app and its data API).
    # Anything else, such as ad networks and trackers, is cut off. Empty: no limit.
    browser_hosts: list[str] = []
    # Scroll to the end before reading the page: for content that appears only
    # when scrolled into view (lazy cards, infinite scroll).
    browser_scroll: bool = False
    seeds: list[HttpUrl] = Field(min_length=1)
    include: list[str] = Field(min_length=1)
    exclude: list[str] = []
    max_depth: int = Field(ge=0)
    # A lower depth limit for URLs matching a pattern: {"^/anime/\d+,": 2} lets
    # show pages be at most 2 links from a seed while the index keeps max_depth.
    depth_limits: dict[str, int] = {}
    # Follow only links inside these CSS selectors (the anchor itself or an
    # ancestor matches), for example a show's "Relations" box. Other links are
    # still stored, just not crawled. Empty: every link may be followed.
    follow: list[str] = []
    max_pages: int = Field(ge=1)
    requests_per_second: float = Field(gt=0)
    fields: dict[str, FieldRule] = {}
    # Which fields go into the retrieval chunks as a "Facts" section (rag/chunker.py).
    # None: all of them. Leave out fields that only repeat the page text.
    index_fields: list[str] | None = None
    cover: CoverRule | None = None  # the show's cover image, if the site has one
    # Cleaning (processing/clean.py). All optional; the generic rules cover most pages.
    title_selector: str | None = None  # where the page title is, if not the first <h1>
    remove: list[str] = []  # extra clutter to drop, as CSS selectors
    # Elements to treat as headings of this level (1-6), e.g. each show card's title.
    headings: dict[str, int] = {}
    # Elements whose <br>-separated lines are a list (one related title per line).
    line_lists: list[str] = []

    @field_validator("include", "exclude")
    @classmethod
    def patterns_compile(cls, patterns: list[str]) -> list[str]:
        for pattern in patterns:
            try:
                re.compile(pattern)
            except re.error as exc:
                raise ValueError(f"invalid regex {pattern!r}: {exc}") from exc
        return patterns

    @field_validator("depth_limits")
    @classmethod
    def depth_limit_patterns_compile(cls, limits: dict[str, int]) -> dict[str, int]:
        cls.patterns_compile(list(limits))
        if any(depth < 0 for depth in limits.values()):
            raise ValueError("depth_limits must be 0 or more")
        return limits

    @field_validator("headings")
    @classmethod
    def heading_rules_are_valid(cls, headings: dict[str, int]) -> dict[str, int]:
        cls.follow_selectors_compile(list(headings))
        if any(not 1 <= level <= 6 for level in headings.values()):
            raise ValueError("heading levels must be 1 to 6")
        return headings

    @field_validator("follow", "line_lists")
    @classmethod
    def follow_selectors_compile(cls, selectors: list[str]) -> list[str]:
        import soupsieve

        for selector in selectors:
            try:
                soupsieve.compile(selector)
            except soupsieve.SelectorSyntaxError as exc:
                raise ValueError(f"invalid CSS selector {selector!r}: {exc}") from exc
        return selectors

    @model_validator(mode="after")
    def check_consistency(self) -> Self:
        for seed in self.seeds:
            if seed.host not in self.allowed_hosts:
                raise ValueError(f"seed {seed} is not on an allowed host {self.allowed_hosts}")
        unknown = set(self.index_fields or []) - set(self.fields)
        if unknown:
            raise ValueError(f"index_fields names fields that do not exist: {sorted(unknown)}")
        if self.fetch_mode == "browser" and not self.browser_wait_for:
            raise ValueError("fetch_mode 'browser' needs browser_wait_for")
        return self

    def allows_host(self, url: str) -> bool:
        return urlsplit(url).hostname in self.allowed_hosts

    def allows_path(self, url: str) -> bool:
        """Include/exclude check on path + query. robots.txt is checked elsewhere."""
        parts = urlsplit(url)
        if not self.allows_host(url):
            return False
        target = parts.path + (f"?{parts.query}" if parts.query else "")
        if any(re.search(pattern, target) for pattern in self.exclude):
            return False
        return any(re.search(pattern, target) for pattern in self.include)

    def depth_limit(self, url: str) -> int:
        """The deepest a URL may be crawled: max_depth, or lower by depth_limits."""
        parts = urlsplit(url)
        target = parts.path + (f"?{parts.query}" if parts.query else "")
        limits = [d for pattern, d in self.depth_limits.items() if re.search(pattern, target)]
        return min([self.max_depth, *limits])


class SitesFile(BaseModel):
    model_config = ConfigDict(extra="forbid")

    sites: list[SiteConfig] = Field(min_length=1)

    @model_validator(mode="after")
    def unique_keys(self) -> Self:
        keys = [site.key for site in self.sites]
        if len(keys) != len(set(keys)):
            raise ValueError(f"duplicate site keys in {keys}")
        return self


def load_sites(path: Path | None = None) -> dict[str, SiteConfig]:
    """Read and validate the sites file (``SITES_FILE``). Raises on any invalid entry."""
    path = path or get_settings().sites_file
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    return {site.key: site for site in SitesFile.model_validate(raw).sites}
