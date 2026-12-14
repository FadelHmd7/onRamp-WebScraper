# Automatic RAG / GraphRAG routing (A2)

The route model (groq:openai/gpt-oss-20b) and the fallback rule chose a mode for each of the 30 questions. Scores per question come from the two full runs with the same settings (`rag-small-k8.json`, `graph-small-k8.json`; partial counts half, an unanswerable question counts 1 when refused); "auto" takes the verdict of the mode chosen. A choice is right when that mode scored at least as well as the other. The model answered 29 of 30 routing calls itself.

| Category | n | RAG | GraphRAG | Auto (model) | Auto (rule) | Best of both | Model chose GraphRAG | Model's choice right |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| single_fact | 10 | 90% | 100% | **90%** | 90% | 100% | 0% | 90% |
| multi_source | 6 | 58% | 42% | **58%** | 58% | 58% | 0% | 100% |
| multi_hop | 8 | 38% | 62% | **62%** | 56% | 62% | 88% | 100% |
| listing | 2 | 25% | 25% | **25%** | 25% | 50% | 0% | 50% |
| unanswerable | 4 | 100% | 100% | **100%** | 100% | 100% | 0% | 100% |
| answerable | 26 | 62% | 69% | **69%** | 67% | 75% | 27% | 92% |
| all | 30 | 67% | 73% | **73%** | 72% | 78% | 23% | 93% |

| Id | Category | RAG | Graph | Model chose | Rule chose | Model's reason |
| --- | --- | ---: | ---: | --- | --- | --- |
| S01 | single_fact | 1.0 | 1.0 | rag | rag | Single fact can be found directly in the page text |
| S02 | single_fact | 1.0 | 1.0 | rag | rag | Single fact about Naruto’s first air date, no relation chains needed |
| S03 | single_fact | 1.0 | 1.0 | rag | rag | Direct fact from a single page |
| S04 | single_fact | 1.0 | 1.0 | rag | rag | Direct answer from a single page. |
| S05 | single_fact | 1.0 | 1.0 | rag | rag | one step: the director is listed directly on the page |
| S06 | single_fact | 1.0 | 1.0 | rag | rag | Single value answer, no relation chain needed |
| S07 | single_fact | 0.0 | 1.0 | rag ✗ | rag ✗ | One value from AniChart's page |
| S08 | single_fact | 1.0 | 1.0 | rag | rag | Directly asks for ANN's listed genres for a single work. |
| S09 | single_fact | 1.0 | 1.0 | rag | rag | Directly fetch the screenplay writer from the film's page. |
| S10 | single_fact | 1.0 | 1.0 | rag | rag | The answer is a single value (the year 2014) that can be found directly on the work's page. |
| M01 | multi_source | 1.0 | 0.5 | rag | rag | single step: directly comparing ratings |
| M02 | multi_source | 0.0 | 0.0 | rag | rag | Single value comparison from each site |
| M03 | multi_source | 0.5 | 0.5 | rag | rag | Single-step retrieval of air dates from each site |
| M04 | multi_source | 1.0 | 0.5 | rag | rag | One-step comparison of episode counts on each site |
| M05 | multi_source | 0.5 | 0.5 | rag | rag | Single-step retrieval of ratings from each website. |
| M06 | multi_source | 0.5 | 0.5 | rag | rag | It compares a value across the sites: each page's text has it. |
| H01 | multi_hop | 0.5 | 1.0 | graph | graph | Two steps: Dragon Ball GT is a sequel to Dragon Ball Z, then find the series director of Dragon Ball Z |
| H02 | multi_hop | 0.5 | 0.5 | graph | graph | two steps: Boruto is a sequel to Naruto, then get episodes count from aniSearch |
| H03 | multi_hop | 0.5 | 1.0 | graph | graph | Two steps: find sequel relation from AniChart, then get first air date from ANN |
| H04 | multi_hop | 1.0 | 1.0 | rag | graph | Answer can be found directly on aniSearch page for Naruto. |
| H05 | multi_hop | 0.5 | 1.0 | graph | rag ✗ | two steps: get Dragon Ball Daima's director, then find other series that director worked on |
| H06 | multi_hop | 0.0 | 0.0 | graph | graph | two steps: find the director of Dragon Ball Super: Broly, then find the One Piece movie directed by that director |
| H07 | multi_hop | 0.0 | 0.0 | graph | graph | Two steps: find the series Boruto is a sequel to, then get that series' director. |
| H08 | multi_hop | 0.0 | 0.5 | graph | graph | Two steps: Dragon Ball Z is a sequel to Dragon Ball, then get Dragon Ball's rating on aniSearch |
| L01 | listing | 0.0 | 0.5 | rag ✗ | graph | Single-step lookup for movies directed by Kenji Kodama on ANN |
| L02 | listing | 0.5 | 0.0 | rag | graph ✗ | Single-step relation: movie to director |
| U01 | unanswerable | 1.0 | 1.0 | rag | rag | Direct fact retrieval from a single work's page |
| U02 | unanswerable | 1.0 | 1.0 | rag | rag | The question asks for a single numeric value from the movie's page, which can be retrieved directly. |
| U03 | unanswerable | 1.0 | 1.0 | rag | rag | Single fact from a person’s page. |
| U04 | unanswerable | 1.0 | 1.0 | rag | rag | Direct answer from a single site's page |
