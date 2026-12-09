# Retrieval strategy comparison

Compared the same 12 answerable questions from the verified PostgreSQL fixture. Measured one warm sequential run per strategy through local psql processes.

| Strategy | Complete records | Complete excerpts | Recall@5 | Precision@5 | MRR | nDCG@5 | Median latency |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| keyword | 12/12 | 12/12 | 1.000 | 0.267 | 0.892 | 0.918 | 462 ms |
| semantic | 7/12 | 7/12 | 0.625 | 0.150 | 0.500 | 0.499 | 348 ms |
| hybrid | 9/12 | 9/12 | 0.833 | 0.217 | 0.787 | 0.762 | 844 ms |

Semantic mode uses one opening projection per item and exact pgvector cosine distance. Hybrid mode uses reciprocal rank fusion with k=60, up to 30 candidates per list and five returned records. Keyword remains the workspace default because it passed the approved evidence and filter acceptance checks.
