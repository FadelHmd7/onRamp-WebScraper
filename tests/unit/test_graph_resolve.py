import pytest

from onramp_scraper.graph.identity import normalize
from onramp_scraper.graph.resolve import same_person, title_words


@pytest.mark.parametrize(
    ("a", "b", "rule"),
    [
        ("Oda Eiichiro", "Eiichiro Oda", "person-order"),
        ("K. Tanaka", "Kohei Tanaka", "person-initial"),
        ("Ko Tanaka", "Kohei Tanaka", "person-initial"),
        ("Kenji Tanaka", "Kohei Tanaka", None),  # same initial, different name
        ("Kohei Tanaka", "Kohei Suzuki", None),
        ("Tanaka", "Kohei Tanaka", None),  # one word is too little to go on
        ("Kohei Tanaka", "Kouhei Tanaka", None),  # already one key: not this rule's job
    ],
)
def test_same_person(a: str, b: str, rule: str | None) -> None:
    assert same_person(normalize(a), normalize(b)) == rule


def test_title_words_drop_filler() -> None:
    a = title_words(normalize("One Piece Film: Strong World - Episode 0"))
    b = title_words(normalize("One Piece: Strong World Episode 0"))
    assert a == b
    assert title_words(normalize("Dragon Ball Z: Bio-Broly")) != title_words(
        normalize("Dragon Ball Z: Broly")
    )


def test_a_repeated_word_or_another_order_is_a_different_title() -> None:
    first = title_words(normalize("Arakawa Under the Bridge"))
    assert title_words(normalize("Arakawa Under the Bridge x Bridge")) != first
    assert title_words(normalize("Bocchi the Rock! Re:")) != title_words(
        normalize("Bocchi the Rock! Re:Re:")
    )
    # AniChart: "Duel Masters Zero" (Fall 2007) is the sequel to "Zero Duel Masters"
    assert title_words(normalize("Zero Duel Masters")) != title_words(
        normalize("Duel Masters Zero")
    )
