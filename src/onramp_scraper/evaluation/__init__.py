"""Part B evaluation: run eval/questions.json through POST /ask and score it.

``questions`` loads the question set, ``judge`` grades an answer with the
``judge`` model, ``scoring`` computes Recall@5, correctness and refusals per
category, and ``runner`` ties them together with a cache so that a re-run
calls neither the API nor the judge again. ``scripts/eval/run.py`` is the CLI.
"""
