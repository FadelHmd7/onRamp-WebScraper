# Evaluation: rag-large-k8

Mode `rag`, setting `large`, top 8 sources, re-ranking off; answers by `groq:openai/gpt-oss-120b`, judge `groq:qwen/qwen3.8-27b`; 2026-12-07T11:01:17+00:00.

| Category | n | Recall@5 | Correct | Partial | Score | Refused | Errors | Avg s |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| single_fact | 10 | 100% | 100% | 0% | 100% | 0% | 0 | 17.8 |
| multi_source | 6 | 83% | 33% | 33% | 50% | 17% | 0 | 3.8 |
| multi_hop | 8 | 75% | 0% | 50% | 25% | 50% | 0 | 5.2 |
| listing | 2 | 50% | 0% | 50% | 25% | 50% | 0 | 3.2 |
| unanswerable | 4 | - | 0% | 0% | 100% | 100% | 0 | 4.8 |
| answerable | 26 | 85% | 46% | 27% | 60% | 23% | 0 | 9.6 |
| all | 30 | 85% | 40% | 23% | 65% | 33% | 0 | 8.9 |

Score counts a partial answer as half. Refused: for unanswerable questions the share correctly refused, for the others the share wrongly refused.

## Questions not fully correct

| Id | Outcome | Recall@5 | Judge's reason |
| --- | --- | --- | --- |
| M01 | incorrect | True | The system answer explicitly contradicts the reference by stating that ANN does not list a rating, whereas the reference states ANN rates it 7.925. |
| M03 | refused | False |  |
| M05 | partial | True | The ANN and aniSearch scores match the reference, but the required AniChart rating is missing. |
| M06 | partial | True | The aniSearch value is correct, but the system denies the ANN count that the reference confirms, so half of the requested facts are covered. |
| H01 | partial | False | The system answer correctly identifies the series as Dragon Ball Z, but incorrectly states that the series director is not listed in the sources instead of providing Daisuke Nishio. |
| H02 | partial | True | The name of the predecessor series is correct, but the episode count (500) is omitted. |
| H03 | partial | True | The system answer correctly identifies Dragon Ball Z as the series, but it fails to provide the first-aired date (April 1, 1989 / 19 April 1989) which is explicitly asked for in the question and provided in the reference. |
| H04 | refused | True |  |
| H05 | partial | True | The system correctly identified the series director of Dragon Ball Daima as Aya Komaki, but incorrectly stated that she did not direct any other series in the data, whereas the reference answer identifies the One Piece TV series (1999) as another series she directed. |
| H06 | refused | True |  |
| H07 | refused | False |  |
| H08 | refused | True |  |
| L01 | refused | True |  |
| L02 | partial | False | The system answer lists two of the three movies asked for but misses "Broly - Second Coming". |
