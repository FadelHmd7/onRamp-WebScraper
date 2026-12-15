# Automatic RAG / GraphRAG routing (A2)

The route model (groq:openai/gpt-oss-20b) and the fallback rule chose a mode for each of the 30 questions. Scores per question come from the two full runs with the same settings (`rag-small-k8.json`, `graph-small-k8.json`; partial counts half, an unanswerable question counts 1 when refused); "auto" takes the verdict of the mode chosen. A choice is right when that mode scored at least as well as the other. The model answered 25 of 30 routing calls itself.

| Category | n | RAG | GraphRAG | Auto (model) | Auto (rule) | Best of both | Model chose GraphRAG | Model's choice right |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| single_fact | 10 | 90% | 100% | **90%** | 90% | 100% | 0% | 90% |
| multi_source | 6 | 58% | 42% | **58%** | 58% | 58% | 0% | 100% |
| multi_hop | 8 | 38% | 62% | **62%** | 56% | 62% | 100% | 100% |
| listing | 2 | 25% | 25% | **25%** | 25% | 50% | 100% | 50% |
| unanswerable | 4 | 100% | 100% | **100%** | 100% | 100% | 0% | 100% |
| answerable | 26 | 62% | 69% | **69%** | 67% | 75% | 38% | 92% |
| all | 30 | 67% | 73% | **73%** | 72% | 78% | 33% | 93% |

| Id | Category | RAG | Graph | Model chose | Rule chose | Model's reason |
| --- | --- | ---: | ---: | --- | --- | --- |
| S01 | single_fact | 1.0 | 1.0 | rag | rag | Single fact about a work |
| S02 | single_fact | 1.0 | 1.0 | rag | rag | Single fact about Naruto TV series premiere |
| S03 | single_fact | 1.0 | 1.0 | rag | rag | Single step: find studio from aniSearch page |
| S04 | single_fact | 1.0 | 1.0 | rag | rag | single value answer |
| S05 | single_fact | 1.0 | 1.0 | rag | rag | Single fact about director |
| S06 | single_fact | 1.0 | 1.0 | rag | rag | single value answer |
| S07 | single_fact | 0.0 | 1.0 | rag ✗ | rag ✗ | Single source answer needed |
| S08 | single_fact | 1.0 | 1.0 | rag | rag | Single source query for genres on ANN page |
| S09 | single_fact | 1.0 | 1.0 | rag | rag | Single fact about the screenplay of One Piece Film Z |
| S10 | single_fact | 1.0 | 1.0 | rag | rag | Direct question about a single fact (season) about Dragon Ball Daima. |
| M01 | multi_source | 1.0 | 0.5 | rag | rag | Compare rating on two sites |
| M02 | multi_source | 0.0 | 0.0 | rag | rag | Single value question about episode count from specific sites |
| M03 | multi_source | 0.5 | 0.5 | rag | rag | Single fact from each site |
| M04 | multi_source | 1.0 | 0.5 | rag | rag | Single source question about episode count |
| M05 | multi_source | 0.5 | 0.5 | rag | rag | single step: compare ratings |
| M06 | multi_source | 0.5 | 0.5 | rag | rag | single comparison of episode counts |
| H01 | multi_hop | 0.5 | 1.0 | graph | graph | two steps: find predecessor, then find its director |
| H02 | multi_hop | 0.5 | 0.5 | graph | graph | It follows a relation from one work to another. (the route model said RAG) |
| H03 | multi_hop | 0.5 | 1.0 | graph | graph | two steps: the series Dragon Ball Daima continues, then its first air date |
| H04 | multi_hop | 1.0 | 1.0 | graph | graph | two steps: Naruto Shippuuden is a sequel to Naruto, then find the studio of Naruto |
| H05 | multi_hop | 0.5 | 1.0 | graph | rag ✗ | two steps: find the director of Dragon Ball Daima, then list other series that director worked on |
| H06 | multi_hop | 0.0 | 0.0 | graph | graph | two steps: find the director of Dragon Ball Super: Broly, then find the One Piece movie directed by that director |
| H07 | multi_hop | 0.0 | 0.0 | graph | graph | It follows a relation from one work to another. (the route model said RAG) |
| H08 | multi_hop | 0.0 | 0.5 | graph | graph | It follows a relation from one work to another. (the route model said RAG) |
| L01 | listing | 0.0 | 0.5 | graph | graph | It lists the works linked to a person. (the route model said RAG) |
| L02 | listing | 0.5 | 0.0 | graph ✗ | graph ✗ | It lists the works linked to a person. (the route model said RAG) |
| U01 | unanswerable | 1.0 | 1.0 | rag | rag | single value answer from a page |
| U02 | unanswerable | 1.0 | 1.0 | rag | rag | Single value answer from a page |
| U03 | unanswerable | 1.0 | 1.0 | rag | rag | single fact about a person |
| U04 | unanswerable | 1.0 | 1.0 | rag | rag | direct fact from a page |
