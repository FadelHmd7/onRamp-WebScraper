# Evaluation: rag-small-k8

Mode `rag`, setting `small`, top 8 sources, re-ranking off; answers by `groq:openai/gpt-oss-120b`, judge `groq:qwen/qwen3.8-27b`; 2026-12-06T14:10:20+00:00.

| Category | n | Recall@5 | Correct | Partial | Score | Refused | Errors | Avg s |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| single_fact | 10 | 90% | 80% | 10% | 85% | 10% | 0 | 3.2 |
| multi_source | 6 | 100% | 33% | 50% | 58% | 17% | 0 | 4.2 |
| multi_hop | 8 | 75% | 12% | 50% | 38% | 38% | 0 | 5.4 |
| listing | 2 | 50% | 0% | 50% | 25% | 50% | 0 | 3.1 |
| unanswerable | 4 | - | 0% | 0% | 100% | 100% | 0 | 3.0 |
| answerable | 26 | 85% | 42% | 35% | 60% | 23% | 0 | 4.1 |
| all | 30 | 85% | 37% | 30% | 65% | 33% | 0 | 4.0 |

Score counts a partial answer as half. Refused: for unanswerable questions the share correctly refused, for the others the share wrongly refused.

## Questions not fully correct

| Id | Outcome | Recall@5 | Judge's reason |
| --- | --- | --- | --- |
| S07 | refused | False |  |
| S10 | partial | True | The system answer correctly states the Fall 2024 season but omits the specific first-air date (11 October 2024) provided in the reference. |
| M02 | refused | True |  |
| M03 | partial | True | The 19 April 1989 date for ANN is correct, but the system incorrectly states that aniSearch and AniChart do not list a date, whereas the reference says they both give 26 April 1989. |
| M05 | partial | True | The system correctly identifies the ANN and aniSearch ratings but fails to provide the AniChart rating (82%) and instead claims no data is found. |
| M06 | partial | True | The aniSearch count of 1200 is correct, but the reference fact for ANN (1179 episodes) is omitted and the system claims ANN does not provide that number. |
| H01 | partial | False | It correctly identifies the predecessor series (Dragon Ball Z) but fails to name the required series director, Daisuke Nishio. |
| H02 | partial | True | The system correctly identifies Naruto: Shippuden as the predecessor series but incorrectly claims the episode count is not provided, whereas the reference states it has 500 episodes. |
| H03 | partial | True | The system correctly identifies Dragon Ball Z as the predecessor but fails to provide the first air date which is the second key part of the question. |
| H05 | partial | True | The system correctly identified Aya Komaki as the director but failed to mention her direction of the One Piece TV series (1999), which is a key fact in the reference answer. |
| H06 | refused | True |  |
| H07 | refused | False |  |
| H08 | refused | True |  |
| L01 | refused | True |  |
| L02 | partial | False | The answer lists two of the three DBZ movies directed by Yamauchi (Broly and Fusion Reborn) but omits Broly – Second Coming. |
