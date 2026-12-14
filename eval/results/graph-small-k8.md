# Evaluation: graph-small-k8

Mode `graph`, setting `small`, top 8 sources, re-ranking off; answers by `groq:openai/gpt-oss-120b`, judge `groq:qwen/qwen3.8-27b`; 2026-12-08T11:08:00+00:00.

| Category | n | Recall@5 | Correct | Partial | Score | Refused | Errors | Avg s |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| single_fact | 10 | 90% | 100% | 0% | 100% | 0% | 0 | 19.2 |
| multi_source | 6 | 100% | 0% | 83% | 42% | 17% | 0 | 25.5 |
| multi_hop | 8 | 100% | 50% | 25% | 62% | 12% | 0 | 7.9 |
| listing | 2 | 100% | 0% | 50% | 25% | 0% | 0 | 5.8 |
| unanswerable | 4 | - | 0% | 0% | 100% | 100% | 0 | 2.6 |
| answerable | 26 | 96% | 54% | 31% | 69% | 8% | 0 | 16.1 |
| all | 30 | 96% | 47% | 27% | 73% | 20% | 0 | 14.3 |

Score counts a partial answer as half. Refused: for unanswerable questions the share correctly refused, for the others the share wrongly refused.

## Questions not fully correct

| Id | Outcome | Recall@5 | Judge's reason |
| --- | --- | --- | --- |
| M01 | partial | True | The system answer correctly identifies the aniSearch rating but incorrectly claims that ANN does not provide a rating, whereas the reference answer states the ANN rating is 7.925. |
| M02 | refused | True |  |
| M03 | partial | True | The system answer correctly identifies the ANN date but provides a vague season for aniSearch and AniChart, omitting the specific air date of April 26, 1989. |
| M04 | partial | True | The system answer incorrectly states that ANN records 293 episodes in another entry, contradicting the reference answer which attributes the 293 figure to aniSearch (and AniChart), while ANN lists 67. |
| M05 | partial | True | The ANN and aniSearch ratings match the reference, but the system answer incorrectly claims no information is present for AniChart, whereas the reference explicitly provides "82%" for AniChart. |
| M06 | partial | True | The system answer correctly identifies the aniSearch count but incorrectly states that ANN does not provide an episode count, missing the reference fact that ANN lists 1179 episodes. |
| H02 | partial | True | The system answer correctly identifies the predecessor series as Naruto Shippūden, but it states that the episode count is missing rather than providing the correct count of 500 episodes. |
| H06 | refused | True |  |
| H07 | incorrect | True | The system answer incorrectly identifies the series being sequenced as the movie rather than the Naruto Shippuuden series, and consequently fails to name the required director, Yasuaki Kurotsu. |
| H08 | partial | True | The system answer correctly identifies the series as Dragon Ball, but it claims the rating is not provided, whereas the reference answer states the rating is 3.62/5 (72/100). |
| L01 | partial | True | The system answer correctly lists two of the seven movies but omits the remaining five. |
| L02 | incorrect | True | The system answer incorrectly identifies 'Moetsukiro!! Nessen, Ressen, Chōgekisen' as a distinct entry to Broly - The Legendary Super Saiyan; according to the source, that title is a typo/variant name for Broly - The Legendary Super Saiyan, so the system fails to list Broly - Second Coming and misrepresents the franchise title of Fusion Reborn. |
