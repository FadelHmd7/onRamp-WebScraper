# Evaluation: rag-small-k8-rerank

Mode `rag`, setting `small`, top 8 sources, re-ranking on; answers by `groq:openai/gpt-oss-120b`, judge `groq:qwen/qwen3.8-27b`; 2026-12-07T10:12:27+00:00.

| Category | n | Recall@5 | Correct | Partial | Score | Refused | Errors | Avg s |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| single_fact | 10 | 100% | 100% | 0% | 100% | 0% | 0 | 66.8 |
| multi_source | 6 | 83% | 67% | 17% | 75% | 17% | 0 | 60.6 |
| multi_hop | 8 | 75% | 25% | 50% | 50% | 25% | 0 | 50.3 |
| listing | 2 | 100% | 0% | 50% | 25% | 50% | 0 | 38.8 |
| unanswerable | 4 | - | 0% | 0% | 100% | 100% | 0 | 43.9 |
| answerable | 26 | 88% | 62% | 23% | 73% | 15% | 0 | 58.1 |
| all | 30 | 88% | 53% | 20% | 77% | 27% | 0 | 56.2 |

Score counts a partial answer as half. Refused: for unanswerable questions the share correctly refused, for the others the share wrongly refused.

## Questions not fully correct

| Id | Outcome | Recall@5 | Judge's reason |
| --- | --- | --- | --- |
| M02 | refused | False |  |
| M05 | partial | True | The system correctly states the scores for aniSearch (3.80 / 5) and AniChart (82%), but it fails to provide the specific average score for ANN (7.791) requested in the question. |
| H01 | partial | False | The system answer correctly identifies Dragon Ball Z as the series Dragon Ball GT is a sequel to, but it fails to provide the series director (Daisuke Nishio) required by the question, instead claiming the information is unavailable. |
| H03 | partial | True | The system answer correctly identifies Dragon Ball Z as the preceding series but claims the first-air date provided by ANN is missing, whereas the reference confirms it as 19 April 1989. |
| H05 | partial | True | The system correctly identifies Aya Komaki as the director but states she did not direct any other series in the data, whereas the reference indicates she also directed the One Piece TV series. |
| H06 | refused | True |  |
| H07 | refused | False |  |
| H08 | partial | True | Correctly identifies Dragon Ball as the predecessor series but incorrectly states the aniSearch rating is not provided. |
| L01 | refused | True |  |
| L02 | partial | True | The system answer includes Broly – The Legendary Super Saiyan and Fusion Reborn, but omits Broly – Second Coming. |
