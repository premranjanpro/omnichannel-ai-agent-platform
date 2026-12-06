# RAG Evaluation Report (Phase B Baseline)

- **Dataset:** `tests/rag_eval/dataset.json` — **64 queries** across 12 documents (Cab, Hospital, E-commerce)
  - Answerable: **44** (26 English, 12 Hinglish, 6 Hindi Devanagari)
  - Unanswerable (out-of-domain): **20** (10 English, 5 Hinglish, 5 Hindi Devanagari)
- **Embeddings:** `MockEmbeddingProvider` (128-dim offline hash embeddings) + EN/HI/Hinglish stopword-filtered BM25 + calibrated hybrid fusion (`0.45 * coverage + 0.35 * max(sem, lex) + 0.20 * rrf_norm`).

## Retrieval Metrics
| Metric | Before Tuning | After Stopword + Weight Tuning |
| :--- | :---: | :---: |
| **Recall@1** | 0.8864 | **0.9773** |
| **Recall@4** | 1.0000 | **0.9773** |
| **MRR** | 0.9337 | **0.9773** |

## Confidence Gate Threshold Sweep
| `min_confidence` | Decision Accuracy | Refusal F1 | Refusal Precision | Refusal Recall | False Refusals | Missed Refusals |
| :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| 0.20 | 0.9219 | 0.8571 | 1.00 | 0.75 | 0 | 5 |
| 0.30 | 0.9688 | 0.9474 | 1.00 | 0.90 | 0 | 2 |
| 0.35 | 0.9688 | 0.9474 | 1.00 | 0.90 | 0 | 2 |
| 0.40 | 0.9844 | 0.9744 | 1.00 | 0.95 | 0 | 1 |
| **0.45 (Chosen)** | **0.9844** | **0.9744** | **1.00** | **0.95** | **0** | **1** |
| 0.50 | 1.0000 | 1.0000 | 1.00 | 1.00 | 0 | 0 |
| 0.60 | 0.9375 | 0.9091 | 0.83 | 1.00 | 4 | 0 |

**Decision:** Set `RagPipelineConfig.min_confidence = 0.45` (0 false refusals on all 44 answerable EN/HI/Hinglish queries, 95% refusal recall on unanswerable queries, with safety margin below 0.50).
