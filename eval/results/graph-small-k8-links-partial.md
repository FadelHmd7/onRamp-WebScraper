# Evaluation: graph-small-k8-links-partial

Mode `graph`, setting `small`, top 8 sources, re-ranking off; answers by `groq:openai/gpt-oss-120b`, judge `groq:qwen/qwen3.8-27b`; 2026-12-08T11:13:06+00:00.

| Category | n | Recall@5 | Correct | Partial | Score | Refused | Errors | Avg s |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| multi_hop | 8 | 100% | 38% | 12% | 44% | 25% | 0 | 3.6 |
| answerable | 8 | 100% | 38% | 12% | 44% | 25% | 0 | 3.6 |
| all | 8 | 100% | 38% | 12% | 44% | 25% | 0 | 3.6 |

Score counts a partial answer as half. Refused: for unanswerable questions the share correctly refused, for the others the share wrongly refused.

## Questions not fully correct

| Id | Outcome | Recall@5 | Judge's reason |
| --- | --- | --- | --- |
| H02 | partial | True | The answer correctly identifies the series as Naruto Shippūden but fails to provide the required episode count of 500. |
| H05 | incorrect | True | The system correctly identifies Aya Komaki as the director of Dragon Ball Daima but incorrectly states that she did not direct any other series in the data, whereas the reference confirms she directed the One Piece TV series. |
| H06 | refused | True |  |
| H07 | incorrect | True | The system answer incorrectly names Hayato Date as the director, whereas the reference states Yasuaki Kurotsu (and Chiaki Kon) are the directors. |
| H08 | refused | True |  |
