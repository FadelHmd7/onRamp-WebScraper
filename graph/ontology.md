# Knowledge graph ontology (Phase 2, Part C, Track 1)

The graph holds the production facts of the anime in our three sites: which work follows which, who made it, which studio, when it aired and what it is about. These facts form chains across pages, which vector search alone does not follow. For example, AniChart says which series a show is a sequel to, and ANN says who directed that series.

Only the types below exist. The extraction prompt lists them, validation rejects anything else (`kg_rejections`), and free-form relation names are never stored.

## Node types (6)

| Type | What it is | Properties | Identity rule (the node's `key`) |
| --- | --- | --- | --- |
| `Anime` | One animated work: a TV series, movie, OVA, special or web series. A sequel series is its own node. | `name`; `format`: `tv`, `movie`, `ova`, `special`, `web` or `other`; `year`: first release year | **Same normalized title and same first-release year.** Key `normalized title\|year`. A mention without a year (for example "Sequel to Dragon Ball") gets the key `normalized title\|?` and is merged into the year-keyed node with the same title when there is exactly one (G5). Titles are normalized by the shared rule (below) after removing a trailing format or number tag: "(TV)", "(TV 1999)", "(movie 12)", "(OAV)", "(special)". |
| `Franchise` | The original work a family of anime comes from: the "One Piece" of "adapted from One Piece (manga)". | `name` | Same normalized name. |
| `Studio` | An animation studio or production company. | `name` | Same normalized name after removing legal forms ("Co., Ltd.", "Inc.", "Corporation", "K.K.") and the word "Studio": "Studio Pierrot", "Pierrot Co., Ltd." and "Pierrot" are one studio. |
| `Person` | A credited person (director, writer, composer, original creator, …). | `name` | Same normalized name, in the order the source gives it (ANN gives given name first). Looser rule (G5): same surname and a compatible first initial credited on the same work. |
| `Genre` | A genre or theme tag. | `name` | Same normalized name ("Fighting-Shounen" and "fighting shounen" are one). |
| `Season` | An anime broadcast season. | `name` ("Fall 1999"), `season` (`winter`, `spring`, `summer`, `fall`), `year` | Same season and year. Key `1999-fall`. |

**Shared normalization:** Unicode NFKC, lower case, accents removed, long vowels folded ("ō", "ou", "oo" → "o"; "ū", "uu" → "u"), "&" → "and", punctuation and dashes → spaces, spaces collapsed. "Kōhei Tanaka", "Kouhei Tanaka" and "Kohei Tanaka" are one key. Every name a node was found under is kept in `kg_alias`, with the source it came from.

## Edge types (7, plus one optional)

| Type | From → to | Properties | Meaning |
| --- | --- | --- | --- |
| `RELATED_TO` | `Anime` → `Anime` | `kind`: `sequel`, `side_story`, `spin_off`, `summary`, `remake` or `other` (extraction may also say `prequel`, stored reversed) | The target is a `kind` of the source: "One Piece: The Movie is a sequel of One Piece (TV)" is One Piece (TV) → The Movie, kind `sequel`. A prequel is stored as the reversed sequel, so each pair has one direction. |
| `PART_OF` | `Anime` → `Franchise` | | The work belongs to (is adapted from) the franchise. |
| `CREATED` | `Person` → `Franchise` | | The person created the original work (ANN's "Original creator" and "Original Manga" credits). |
| `WORKED_ON` | `Person` → `Anime` | `role`, as credited ("Director", "Series Director", "Music") | A staff credit. |
| `PRODUCED_BY` | `Anime` → `Studio` | | The studio that made the work. |
| `AIRED_IN` | `Anime` → `Season` | | The work started airing in that season. |
| `HAS_GENRE` | `Anime` → `Genre` | | A genre tag of the work. |
| `LINKS_TO` | `Anime` → `Anime` | | Optional (G9): the page about the source links to the page about the target, from Phase 1's `links` table. It says nothing about how the two works relate, so the walk takes it only when asked (`links: true`). |

An edge is unique on (type, source, target, qualifier), where the qualifier is `kind` or `role` (empty for the others). One edge can be supported by several pieces of evidence from several pages.

## Provenance

Every node and every edge has at least one row in `kg_evidence`: the document version, the page URL, the chunk (for LLM facts) or the field name (for selector facts), and the supporting text, which must occur in that chunk or field. A fact without evidence is deleted (G6).

## Where facts come from

- **Selector fields, no LLM (G3).**
  - ANN: the page's own work (title, year from `first_aired`, format from the title tag), `staff` → `WORKED_ON`, `genres` and `themes` → `HAS_GENRE`.
  - aniSearch show pages: `studio` → `PRODUCED_BY`, `season` → `AIRED_IN`, `main_genres` and `genres` → `HAS_GENRE`, `type` → format.
  - AniChart season pages: each show card's title, studio, genres, start date and its "Sequel to …" / "Prequel to …" line, read from the card's blocks.
- **LLM per chunk (G4).** The free-text relations: ANN's "adapted from …" and "Related anime" lists, aniSearch's "Relations" box, and staff or studio facts in descriptions. These are ANN pages and aniSearch show pages; aniSearch's index pages and AniChart need no LLM.
- **Links between stored pages (G9).** `graph/links.py`: a page whose `title` evidence names exactly one work is that work's page; a link from its current version to another such active page is a `LINKS_TO` edge, with the link text as evidence (field `links`). Built by `python -m onramp_scraper.graph.cli links`; `--drop` removes them all.

## Three multi-hop questions the graph answers

1. **"Dragon Ball GT is a sequel to which series, and who was that series' series director according to ANN?"** Dragon Ball GT ←`RELATED_TO {sequel}`— Dragon Ball Z (AniChart card, Winter 1996) ←`WORKED_ON {Series Director}`— Daisuke Nishio (ANN staff of Dragon Ball Z).
2. **"Which studio made the series that Naruto: Shippuuden is a sequel to, according to aniSearch?"** Naruto: Shippuuden ←`RELATED_TO {sequel}`— Naruto (AniChart, Winter 2007) —`PRODUCED_BY`→ Pierrot (aniSearch's Naruto page, "Pierrot Co., Ltd.").
3. **"The director of Dragon Ball Super: Broly also directed which One Piece movie?"** Dragon Ball Super: Broly ←`WORKED_ON {Director}`— Tatsuya Nagamine —`WORKED_ON {Director}`→ One Piece Film Z, which is `PART_OF` One Piece (both ANN staff lists).

Each chain crosses two pages, and the first two cross two sites. The middle node is matched by the Anime identity rule ("Dragon Ball Z" on AniChart with 1989 and "Dragon Ball Z (TV)" on ANN, first aired 1989-04-19).

## Worked chunk

Chunk 0 (`large` setting) of ANN's One Piece (TV 1999) page, `anime.php?id=836`, first lines:

```text
One Piece (TV 1999)
- [adapted from One Piece (manga)]Related anime:
- One Piece: The Movie (2000-03-04, sequel)
- One Piece: Nejimaki Shima no Bōken (movie 2) (2001-03-03, sequel)
- One Piece: Django's Dance Carnival (movie) (2001-03-03)
- One Piece: Strong World Episode 0 (OAV) (2010-04, prequel)
…
```

The prompt gives the page's own work ("One Piece (TV 1999)", from the page title) and the chunk. The model answers with entities and relations, each relation quoting its evidence:

```json
{
  "entities": [
    {"ref": "page", "type": "Anime", "name": "One Piece (TV 1999)", "year": 1999, "format": "tv"},
    {"ref": "f1", "type": "Franchise", "name": "One Piece"},
    {"ref": "a1", "type": "Anime", "name": "One Piece: The Movie", "year": 2000, "format": "movie"},
    {"ref": "a2", "type": "Anime", "name": "One Piece: Django's Dance Carnival", "year": 2001, "format": "movie"},
    {"ref": "a3", "type": "Anime", "name": "One Piece: Strong World Episode 0", "year": 2010, "format": "ova"}
  ],
  "relations": [
    {"type": "PART_OF", "source": "page", "target": "f1", "evidence": "adapted from One Piece (manga)"},
    {"type": "RELATED_TO", "source": "page", "target": "a1", "kind": "sequel", "evidence": "One Piece: The Movie (2000-03-04, sequel)"},
    {"type": "RELATED_TO", "source": "page", "target": "a2", "kind": "other", "evidence": "One Piece: Django's Dance Carnival (movie) (2001-03-03)"},
    {"type": "RELATED_TO", "source": "page", "target": "a3", "kind": "prequel", "evidence": "One Piece: Strong World Episode 0 (OAV) (2010-04, prequel)"}
  ]
}
```

Validation checks every type against this file, each relation's source and target types against the table above, and that every `evidence` string occurs in the chunk text. The model reports a relation as the page states it, so the last one is page → a3, `prequel` ("a3 is the prequel of the page"); the code stores it as the reversed sequel, a3 → page, `sequel`. Django's Dance Carnival has no kind on ANN's list, so it is `other`. After resolution, "One Piece (TV 1999)" here, "One Piece" on aniSearch (Fall 1999) and "ONE PIECE" on AniChart (Fall 1999) are one `Anime` node (`one piece|1999`) with three aliases.
