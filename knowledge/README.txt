Team knowledge base for the S-Card RAG layer.

Every *.md file in this folder is split into sections, embedded with nomic-embed-text and
stored in pgvector (table rag_chunk) when you run:

    docker compose exec backend python -m app.rag.build_index

Add short, sourced documents the assistant should be able to cite, for example a
spam-awareness guide with links to FTC/FCC guidance, or notes from the Sprint 2 report.
Rebuild the index after any change (unchanged chunks are skipped). Files here are
copied into the backend image, so rebuild the image too: docker compose up --build -d
