"""Phase 2 retrieval: chunking, indexing, hybrid search and cited answers.

- ``chunker`` turns a document version's blocks into chunks (two settings).
- ``indexing`` chunks, embeds (through the embedding cache) and stores them.
- ``retrieval`` combines keyword and vector search with reciprocal rank fusion.
- ``answer`` asks the language model to answer only from numbered chunks.

Model work runs on workers; the API sends a job and waits for its result.
"""
