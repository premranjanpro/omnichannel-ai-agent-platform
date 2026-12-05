# AgentOS Learning Labs (`experiments/`)

12 self-contained experiments following `docs/LEARNING_GUIDE.md` so you can inspect, benchmark, and modify each core AI platform mechanism in isolation.

Run any lab with the project virtualenv:
```powershell
.\.venv\Scripts\python.exe experiments\lab_01_tenant_isolation.py
```

| Lab | File | Focus |
|---|---|---|
| 01 | `lab_01_tenant_isolation.py` | JWT & Tenant ID isolation guardrails |
| 02 | `lab_02_chunking_citations.py` | Page-aware text extraction & chunking |
| 03 | `lab_03_hybrid_rag_benchmark.py` | BM25 vs Cosine vs RRF hybrid retrieval benchmark |
| 04 | `lab_04_ssrf_and_tool_approval.py` | SSRF private IP blocking & human approval gate |
| 05 | `lab_05_flow_graph_execution.py` | Deterministic workflow node traversal |
| 06 | `lab_06_vault_fernet_encryption.py` | Tenant credential envelope encryption |
| 07 | `lab_07_whatsapp_hmac_and_24h.py` | Meta X-Hub-Signature-256 & 24h session window |
| 08 | `lab_08_voice_livekit_jwt.py` | LiveKit SIP admin JWT & warm-transfer payload |
| 09 | `lab_09_faq_cache_and_ratelimit.py` | Redis/in-memory FAQ cache & sliding-window limiter |
| 10 | `lab_10_eval_shadow_replay.py` | Prompt A/B comparison & eval scoring |
| 11 | `lab_11_multi_model_routing.py` | Global vs Tenant model fallback resolution |
| 12 | `lab_12_pdf_csv_signed_urls.py` | Minimal PDF/CSV generation & JWT signed URLs |
