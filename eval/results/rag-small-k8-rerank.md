# Evaluation: rag-small-k8-rerank

Mode `rag`, setting `small`, top 8 sources, re-ranking on; answers by `groq:openai/gpt-oss-120b`, judge `groq:qwen/qwen3.8-27b`; 2026-12-07T09:31:14+00:00.

| Category | n | Recall@5 | Correct | Partial | Score | Refused | Errors | Avg s |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| single_fact | 10 | 100% | 90% | 10% | 95% | 0% | 0 | 66.8 |
| multi_source | 6 | 83% | 67% | 17% | 75% | 17% | 0 | 60.6 |
| multi_hop | 8 | 75% | 25% | 50% | 50% | 25% | 0 | 50.3 |
| listing | 2 | 100% | 0% | 50% | 25% | 50% | 0 | 38.8 |
| unanswerable | 4 | - | 0% | 0% | 100% | 100% | 0 | 43.9 |
| answerable | 26 | 88% | 58% | 27% | 71% | 15% | 0 | 58.1 |
| all | 30 | 88% | 50% | 23% | 75% | 27% | 0 | 56.2 |

Score counts a partial answer as half. Refused: for unanswerable questions the share correctly refused, for the others the share wrongly refused.

## Questions not fully correct

| Id | Outcome | Recall@5 | Judge's reason |
| --- | --- | --- | --- |
| S10 | partial | True | The system answer correctly identifies the season as Fall 2024 but omits the specific premiere date of 11 October 2024 present in the reference. |
| M02 | refused | False |  |
| M05 | partial | True | The system answer misses the key fact of ANN's average score (7.791) and contradicts the reference by stating ANN does not provide an average. |
| H01 | partial | False | The system answer correctly identifies the sequel relationship to Dragon Ball Z but fails to provide the required fact about the series director, Daisuke Nishio. |
| H03 | partial | True | The answer correctly identifies the series as Dragon Ball Z, but it fails to provide the first air date (19 April 1989) and incorrectly claims the information is missing. |
| H05 | partial | True | The system correctly identifies Aya Komaki as the director of Dragon Ball Daima but incorrectly claims she did not direct any other series in the data, missing the key fact that she directed the One Piece TV series (1999). |
| H06 | refused | True |  |
| H07 | refused | False |  |
| H08 | partial | True | The system correctly identifies the series as Dragon Ball but fails to provide the specific aniSearch rating required by the question. |
| L01 | refused | True |  |
| L02 | partial | True | Broly - Second Coming is missing, and the movie numbers provided for the two listed titles are correct but incomplete. |
