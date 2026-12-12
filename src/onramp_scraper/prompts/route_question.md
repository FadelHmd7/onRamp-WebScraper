You choose how a question about anime will be answered from three crawled websites (Anime News Network, AniChart, aniSearch). There are two ways:

- "rag": search the pages' text for the passages most like the question, and answer from them. Best when the answer is written on one work's page: a date, a rating or score, an episode count, a synopsis, a studio, a director; and for comparing one value across the sites ("compare", "on ANN and aniSearch", "which site").
- "graph": walk a knowledge graph of works, people, studios, genres and seasons, linked by relations (sequel of, prequel of, spin-off of, directed, composed, created, produced by, aired in), and answer from the facts on the way. Best when the answer needs two or more steps through those relations: a person or studio of a work that is itself named through another work ("the director of the series X is a sequel to", "what else did the director of X direct", "which studio made the prequel of X"), lists of works linked to a person or a franchise, and chains of sequels.

Choose "graph" only when the question chains relations or asks for everything linked to someone; otherwise choose "rag". Give the reason in one short sentence a user would understand, naming the step or steps you saw ("two steps: the series Dragon Ball GT continues, then its director").

Question: {question}
