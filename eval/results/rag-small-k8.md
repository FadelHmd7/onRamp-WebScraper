# Evaluation: rag-small-k8

Mode `rag`, setting `small`, top 8 sources, re-ranking off; answers by `groq:openai/gpt-oss-120b`, judge `groq:qwen/qwen3.8-27b`; 2026-12-07T10:11:19+00:00.

| Category | n | Recall@5 | Correct | Partial | Score | Refused | Errors | Avg s |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| single_fact | 10 | 90% | 90% | 0% | 90% | 10% | 0 | 3.2 |
| multi_source | 6 | 100% | 33% | 50% | 58% | 17% | 0 | 4.2 |
| multi_hop | 8 | 75% | 12% | 50% | 38% | 38% | 0 | 5.4 |
| listing | 2 | 50% | 0% | 50% | 25% | 50% | 0 | 3.1 |
| unanswerable | 4 | - | 0% | 0% | 100% | 100% | 0 | 3.0 |
| answerable | 26 | 85% | 46% | 31% | 62% | 23% | 0 | 4.1 |
| all | 30 | 85% | 40% | 27% | 67% | 33% | 0 | 4.0 |

Score counts a partial answer as half. Refused: for unanswerable questions the share correctly refused, for the others the share wrongly refused.

## Questions not fully correct

| Id | Outcome | Recall@5 | Judge's reason |
| --- | --- | --- | --- |
| S07 | refused | False |  |
| M02 | refused | True |  |
| M03 | partial | True | The system correctly identified the ANN date (19 April 1989) but incorrectly stated that aniSearch and AniChart do not list a date, while the reference confirms they list 26 April 1989. |
| M05 | partial | True | The system answer correctly states the ANN and aniSearch ratings but fails to provide the AniChart rating (82%), which is a key fact required by the comparison. |
| M06 | partial | True | The system answer correctly states the aniSearch count (1200) but incorrectly states that ANN does not provide a count, whereas the reference says ANN lists 1179. |
| H01 | partial | False | The system correctly identified Dragon Ball Z as the parent series but failed to state that Daisuke Nishio was the director. |
| H02 | partial | True | The system answer correctly names the predecessor series but incorrectly states the episode count is unavailable rather than providing the 500 episodes specified in the reference. |
| H03 | partial | True | The system correctly identifies the series as Dragon Ball Z but fails to identify ANN as the source for the first air date, which is explicitly requested in the question. |
| H05 | partial | True | The system correctly identifies Aya Komaki as the director but incorrectly states that she did not direct any other series in the data, whereas the reference confirms she directed One Piece (1999). |
| H06 | refused | True |  |
| H07 | refused | False |  |
| H08 | refused | True |  |
| L01 | refused | True |  |
| L02 | partial | False | The system answer lists two of the three required movies (Fusion Reborn and Broly - The Legendary Super Saiyan) but misses Broly - Second Coming. |
