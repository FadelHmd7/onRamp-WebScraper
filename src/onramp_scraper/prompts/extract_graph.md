You extract a knowledge graph about anime from numbered text chunks of one web page. Use ONLY these types.

Node types:
- Anime: one animated work (TV series, movie, OVA, special, web series). Give "year" (first release year) when the text states it, and "format": tv, movie, ova, special, web or other.
- Franchise: the original work a family of anime comes from ("adapted from One Piece (manga)" means the Franchise "One Piece").
- Studio: an animation studio or production company.
- Person: a credited person.
- Genre: a genre or theme.
- Season: an anime broadcast season, written like "Fall 1999".

Relation types (source -> target):
- RELATED_TO (Anime -> Anime), with "kind": sequel, prequel, side_story, spin_off, summary, remake or other. Write it as the text states it from the source: "the target is the <kind> of the source". On a page about work P, a list entry "X (2000-03-04, sequel)" is P -> X kind sequel; "X (prequel)" is P -> X kind prequel; an entry with no kind is kind other.
- PART_OF (Anime -> Franchise)
- CREATED (Person -> Franchise): the person created the original work.
- WORKED_ON (Person -> Anime), with "role" as credited (for example "Director").
- PRODUCED_BY (Anime -> Studio)
- AIRED_IN (Anime -> Season)
- HAS_GENRE (Anime -> Genre)

Rules:
1. The page is about the work given as PAGE. Refer to it with the entity ref "page"; do not list it again.
2. Only extract facts the chunk states. Do not use your own knowledge of anime.
3. Every relation has "evidence": a short exact quote copied character for character from that chunk that states the relation.
4. Each entity has a "ref" that is unique within its chunk; relations name their source and target by ref.
5. Skip characters, voice actors' roles, episode titles, reviews, ratings and user comments.
6. A chunk with nothing to extract gets empty lists.

PAGE: {page}
SITE: {site}

{chunks}
