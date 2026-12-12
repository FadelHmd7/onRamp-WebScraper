# Evaluation: graph-small-k8-toon

Mode `graph`, setting `default`, top 8 sources, re-ranking off; answers by `groq:openai/gpt-oss-120b`, judge `groq:qwen/qwen3.8-27b`; 2026-12-12T12:17:39+00:00.

| Category | n | Recall@5 | Correct | Partial | Score | Refused | Errors | Avg s |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| single_fact | 10 | 100% | 100% | 0% | 100% | 0% | 0 | 2.0 |
| multi_source | 6 | 100% | 17% | 67% | 50% | 17% | 0 | 2.7 |
| multi_hop | 8 | 100% | 50% | 12% | 56% | 25% | 0 | 3.0 |
| listing | 2 | 100% | 50% | 50% | 75% | 0% | 0 | 2.2 |
| unanswerable | 4 | - | 0% | 0% | 100% | 100% | 0 | 1.5 |
| answerable | 26 | 100% | 62% | 23% | 73% | 12% | 0 | 2.5 |
| all | 30 | 100% | 53% | 20% | 77% | 23% | 0 | 2.3 |

Score counts a partial answer as half. Refused: for unanswerable questions the share correctly refused, for the others the share wrongly refused.

## Questions not fully correct

| Id | Outcome | Recall@5 | Judge's reason |
| --- | --- | --- | --- |
| M01 | partial | True | The system correctly identifies the aniSearch rating (4.18/5) but incorrectly states that ANN does not provide a rating, whereas the reference indicates ANN rates it 7.925. |
| M02 | refused | True |  |
| M03 | partial | True | The system provides the correct date for ANN (1989-04-19) and correctly attributes the year/season to aniSearch and AniChart, but it fails to provide the specific date (26 April 1989) for those two sources, stating 'Spring 1989' instead. |
| M05 | partial | True | The ANN and aniSearch ratings are present and correct, but the system answer wrongly states that AniChart does not list a rating, omitting the correct AniChart 82% value. |
| M06 | partial | True | The system provides the correct aniSearch count (1200) but fails to provide the ANN count (1179), stating the information is missing. |
| H02 | incorrect | True | The system answer is incorrect because it claims aniSearch does not provide an episode count, whereas the reference confirms there are 500 episodes. |
| H06 | refused | True |  |
| H07 | refused | True |  |
| H08 | partial | True | The system answer correctly identifies Dragon Ball as the sequel to Dragon Ball Z but falsely claims the rating is unavailable, while the reference provides the correct rating of 3.62 / 5 (72 / 100). |
| L01 | partial | True | The system answer lists 5 of the 7 movies directed by Kenji Kodama (The Time Bombed Skyscraper, The Last Wizard of the Century, Captured in Her Eyes, The Phantom of Baker Street, and Crossroad in the Ancient Capital), but it is missing two movies present in the reference: The Fourteenth Target and Countdown to Heaven. |
