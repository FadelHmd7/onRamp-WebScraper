# RAG vs GraphRAG (G8) and link edges (G9)

The 30 Part B questions (`eval/questions.json`), asked through `POST /ask` in both modes with the same settings: small chunks, top 8 sources, answers by Groq `openai/gpt-oss-120b`, verdicts by Groq `qwen/qwen3.8-27b` with the B3 judge prompt. Full results: `rag-small-k8.md` (7 December) and `graph-small-k8.md` (8 December). Score counts a partial answer as half.

## Per category

| Category | n | RAG Recall@5 | RAG score | RAG refused | Graph Recall@5 | Graph score | Graph refused |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| single_fact | 10 | 90% | 90% | 10% | 90% | **100%** | 0% |
| multi_source | 6 | 100% | **58%** | 17% | 100% | 42% | 17% |
| multi_hop | 8 | 75% | 38% | 38% | 100% | **62%** | 12% |
| listing | 2 | 50% | 25% | 50% | 100% | 25% | 0% |
| unanswerable | 4 | - | 100% | 100% | - | 100% | 100% |
| answerable | 26 | 85% | 62% | 23% | **96%** | **69%** | 8% |

GraphRAG wins on multi-hop (62% against 38%) and on single facts, and it refuses far less often. The walk reaches the second hop's page, so Recall@5 on multi-hop rises from 75% to 100%: for "the director of the series X is a sequel to", RAG retrieves X's page but never the other series' staff list, while the walk goes X → sequel of → Y ← worked on (Director). All four unanswerable questions are still refused in both modes. Graph answers are slower (16 s against 4 s on average): the walk, the evidence pages and a longer prompt.

GraphRAG does worse on multi-source questions (42% against 58%). These questions compare one fact across the three sites (an air date, an episode count, a rating). Their answer sits in each site's page text, which hybrid search finds well; graph mode gives most of the prompt to facts about the work's staff and genres, leaving less room for those chunks. It gets the facts from one or two sites and misses the third.

### The token budget

The first graph run (08:10 UTC) failed three multi-source questions outright: a request of 10,000 to 12,000 tokens is refused by Groq's free tier, which allows 8,000 tokens a request (413). Graph mode now caps its sources (`graph/retrieval.py: fit_budget`): about 3,000 estimated tokens for the graph facts and their chunks, 4,500 in all, cutting a page's facts from the farthest. `scripts/eval/graph_budget.py` measured which questions the cap changes (12 of 30, without calling the chat model); those 12 were asked again, the other 18 answers are the first run's. Without errors the first run scored 75% on multi-hop and 75% on answerable questions; with the cap, 62% and 69%. The cap costs H06 (correct before, refused now), which is the first failure below.

## Three failures

**H06, refused.** "The director of Dragon Ball Super: Broly also directed which One Piece movie?" (expected One Piece Film Z, Tatsuya Nagamine.) The graph has both facts: Nagamine worked on Dragon Ball Super: Broly and on One Piece Film Z, each as Director. The question's word "directed" chooses the `WORKED_ON` edges whose role contains "director", and that matches every Art, CGI, Animation, Trailer and Assistant Director on Broly. Those first-hop facts come before the second hop (Nagamine → One Piece Film Z) and fill the budget, so the model never sees the fact it needs and correctly refuses. Fix: rank an exact role ("Director", "Series Director") above roles that only contain the word, or stop at the first matching person per work.

**H07, incorrect.** "Who directed the series that Boruto: Naruto Next Generations is a sequel to, according to ANN?" (expected Naruto Shippūden; ANN lists Chiaki Kon as director.) The graph knows Boruto is a sequel of Naruto Shippūden (AniChart) and of Naruto, and ANN's Shippūden page gives Chiaki Kon and Hajime Kamegaki as directors. The walk reached them, but at depth 2, after Boruto's own 18 "director" credits; the budget kept Boruto's staff and the ANN relation "sequel of Boruto: Naruto the Movie", and the model answered from that relation. The cause is the same as H06. With link edges the answer was "Hayato Date", Naruto's director: the link edges brought in the first Naruto series, the wrong predecessor.

**L02, incorrect.** "List the Dragon Ball Z movies directed by Shigeyasu Yamauchi." (expected Broly – The Legendary Super Saiyan, Broly – Second Coming and Fusion Reborn.) Here the graph facts were right: all three films, plus two that are not Dragon Ball Z movies (Plan to Destroy the Saiyajin, an OVA, and Dragon Ball Movie 4). The answer listed the first film twice, once by its English title from ANN and once by its Japanese title from aniSearch ("Moetsukiro!! Nessen, Ressen, Chōgekisen"), and dropped Second Coming. aniSearch's page for that film uses the romanized Japanese title, which shares no words with the English one, so identity resolution (G5) keeps two nodes for one film. Fix: merge works by their other titles across sites, which aniSearch lists on the page.

## Link edges (G9)

The eight multi-hop questions again, with `links: true` (the walk also follows `LINKS_TO`, a link from one work's page to another's): `graph-small-k8-links-partial.md`.

| Multi-hop (8) | Recall@5 | Correct | Partial | Score | Refused |
| --- | ---: | ---: | ---: | ---: | ---: |
| Graph, typed edges only | 100% | 50% | 25% | **62%** | 12% |
| Graph with link edges | 100% | 38% | 12% | 44% | 25% |

The link edges make multi-hop worse. A show page links to every related work, its films and other series of the franchise, and a link does not say how two works relate. Within the fan-out and token limits these edges push out typed facts: H05 lost the One Piece credit of Aya Komaki, H07 followed a link to the first Naruto series, and H08 refused. They stay off by default (`links: false`), as decided before the run.
