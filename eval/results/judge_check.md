# Judge check (B3)

Ten answers from the two small-chunk runs, graded by hand against the checked reference answers and compared with the LLM judge (`groq:qwen/qwen3.8-27b`, prompt `prompts/judge_answer.md`). The sample has five answers from the plain run (`rag-small-k8`) and five from the re-ranked run (`rag-small-k8-rerank`), chosen to cover every category except unanswerable (which is scored by refusal, without the judge) and both of the judge's common verdicts. The hand grades were made by Claude, the coding assistant, reading each answer against the reference and the stored page, for the project owner to review.

**Agreement: 9/10 with the first prompt, 10/10 after one revision.**

The one disagreement (S10) was the judge requiring a detail of the reference that the question did not ask for ("Fall 2024" was marked partial for leaving out the exact date). The prompt now requires only the facts the question asks for. While re-judging, a second inconsistency showed up outside the sample: with "a key fact is contradicted" listed under incorrect, the re-ranked H05 answer (first hop right, second denied) became incorrect while the same kind of answer in the plain run stayed partial. So incorrect now means that no asked-for fact is right. With the revised prompt, the only verdict that changed in either run is S10 (partial to correct). The 10/10 is measured on the sample the revision was made from, so it is an optimistic figure; the first prompt's 9/10 is the unbiased one.

| Run | Id | Hand | Judge (first) | Judge (revised) | Note |
| --- | --- | --- | --- | --- | --- |
| plain | S02 | correct | correct | correct | Same date in another format. |
| plain | S10 | correct | partial | correct | The question asks for the season; the answer gives it. The reference's exact date is not asked for. |
| plain | M05 | partial | partial | partial | ANN and aniSearch right; says AniChart has no rating, but it gives 82%. |
| plain | H05 | partial | partial | partial | First hop right (Aya Komaki); denies the second hop (One Piece TV). |
| plain | L02 | partial | partial | partial | Two of the three movies. |
| rerank | S03 | correct | correct | correct | Exact studio. |
| rerank | M03 | correct | correct | correct | All three dates, attributed to the right sites. |
| rerank | M06 | correct | correct | correct | Both episode counts, attributed to the right sites. |
| rerank | H02 | correct | correct | correct | Both hops right. |
| rerank | H04 | correct | correct | correct | Names the studio, which is what the question asks; the intermediate series is implied. |

## The answers

**plain S02.** When did the Naruto TV series first air?

- Reference: 3 October 2002
- Answer: Naruto TV series first aired on October 3, 2002 [1][2].
- Judge (revised): correct. The system answer provides the exact same date (October 3, 2002) as the reference answer, only differing in date format.

**plain S10.** In which season did Dragon Ball Daima start airing?

- Reference: Fall 2024 (first aired 11 October 2024)
- Answer: Dragon Ball Daima began airing in the Fall 2024 season. [1][2][3]
- Judge (revised): correct. The system answer correctly identifies the season as Fall 2024, which matches the key fact in the reference answer.

**plain M05.** Compare Naruto Shippuden's ratings on ANN, aniSearch and AniChart.

- Reference: ANN 7.791; aniSearch 3.80 / 5 (76 / 100); AniChart 82%.
- Answer: ANN rates Naruto Shippuden 7.791 [1]. aniSearch rates it 3.80/5 [2]. No rating from AniChart is found in the provided sources.
- Judge (revised): partial. The system answer correctly states the ANN and aniSearch ratings but fails to provide the AniChart rating (82%), which is a key fact required by the comparison.

**plain H05.** Who is the series director of Dragon Ball Daima on ANN, and which other series in our data did that person direct?

- Reference: Aya Komaki, who is also the director of the One Piece TV series (1999).
- Answer: The series director listed on ANN is Aya Komaki [1]. No other series in the provided data shows Aya Komaki as a director.
- Judge (revised): partial. The system correctly identifies Aya Komaki as the director but incorrectly states that she did not direct any other series in the data, whereas the reference confirms she directed One Piece (1999).

**plain L02.** List the Dragon Ball Z movies directed by Shigeyasu Yamauchi.

- Reference: Broly - The Legendary Super Saiyan (movie 8), Broly - Second Coming (movie 10) and Fusion Reborn (movie 12).
- Answer: Dragon Ball Z: Fusion Reborn (1995) was directed by Shigeyasu Yamauchi [1]. Dragon Ball Z: Broly, the Legendary Super Saiyan (1993) was also directed by Shigeyasu Yamauchi [2].
- Judge (revised): partial. The system answer lists two of the three required movies (Fusion Reborn and Broly - The Legendary Super Saiyan) but misses Broly - Second Coming.

**rerank S03.** Which studio animated the Case Closed (Detective Conan) TV series according to aniSearch?

- Reference: TMS Entertainment Co., Ltd.
- Answer: The Case Closed TV series was animated by TMS Entertainment Co., Ltd. [1]
- Judge (revised): correct. The system answer accurately provides the studio name TMS Entertainment Co., Ltd., which matches the reference answer.

**rerank M03.** When did Dragon Ball Z first air according to ANN, aniSearch and AniChart?

- Reference: ANN gives 19 April 1989; aniSearch and AniChart give 26 April 1989.
- Answer: ANN lists the series premiering on 1989-04-19 [1]; aniSearch records the first publication on 26.04.1989 [2]; AniChart shows the first episode aired on April 26, 1989 [3].
- Judge (revised): correct. The system answer correctly identifies the dates 19 April 1989 for ANN and 26 April 1989 for aniSearch and AniChart, matching the reference answer.

**rerank M06.** Compare the number of One Piece TV episodes on ANN and on aniSearch.

- Reference: ANN lists 1179 episodes; aniSearch lists 1200.
- Answer: ANN lists 1,179 episodes for the One Piece TV series [1], while aniSearch lists 1,200 episodes [2].
- Judge (revised): correct. It provides both accurate numbers (1179 for ANN and 1200 for aniSearch) that the reference answer states.

**rerank H02.** Boruto: Naruto Next Generations is the sequel to which series, and how many episodes does that series have on aniSearch?

- Reference: Naruto: Shippuuden, which has 500 episodes.
- Answer: Boruto: Naruto Next Generations is the sequel to Naruto Shippuden [1] and that series has 500 episodes on aniSearch [2].
- Judge (revised): correct. The system answer correctly identifies 'Naruto Shippuden' as the series and states it has '500 episodes', matching all key facts in the reference answer.

**rerank H04.** Which studio made the series that Naruto: Shippuuden is a sequel to, according to aniSearch?

- Reference: The sequel is to Naruto, made by Pierrot Co., Ltd.
- Answer: Pierrot Co., Ltd. [1]
- Judge (revised): correct. The system answer correctly identifies the studio (Pierrot Co., Ltd.) as requested by the question, matching the reference answer.
