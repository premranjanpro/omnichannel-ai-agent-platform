"""RAG Evaluation Harness: measures Recall@1, Recall@4, MRR, and Refusal Precision/Recall across EN/HI/Hinglish."""

import asyncio
import json
from pathlib import Path
from typing import Any
from uuid import uuid4

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

from app.database.models import Base, Document, IngestionJob, KnowledgeBase, Tenant
from app.rag.ingestion import run_ingestion_job
from app.rag.pipeline import RagPipelineConfig, run_rag_pipeline

DATASET_PATH = Path(__file__).parent / "dataset.json"


async def evaluate_rag_dataset(
    thresholds: list[float] | None = None,
    top_k: int = 4,
) -> dict[str, Any]:
    """Ingest the 64-case EN/HI/Hinglish corpus and measure retrieval + confidence-gate metrics."""
    data = json.loads(DATASET_PATH.read_text(encoding="utf-8"))
    thresholds = thresholds or [0.20, 0.25, 0.30, 0.35, 0.40, 0.45, 0.50, 0.60]

    engine = create_async_engine(
        "sqlite+aiosqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    session_factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)

    per_query: list[dict[str, Any]] = []
    async with session_factory() as db:
        tenant = Tenant(name="EvalTenant", slug=f"eval-{uuid4().hex[:6]}", industry="cab", status="active")
        db.add(tenant)
        await db.flush()
        kb = KnowledgeBase(
            tenant_id=tenant.id,
            name="EvalKB",
            audience_role="all",
            embedding_provider="mock",
            embedding_model="text-embedding-3-small",
            embedding_dimensions=128,
        )
        db.add(kb)
        await db.flush()

        for doc_spec in data["documents"]:
            doc = Document(
                tenant_id=tenant.id,
                knowledge_base_id=kb.id,
                filename=doc_spec["filename"],
                storage_path=f"eval://{doc_spec['filename']}",
                status="queued",
                version=int(doc_spec.get("version", 1)),
            )
            db.add(doc)
            await db.flush()
            job = IngestionJob(
                tenant_id=tenant.id,
                knowledge_base_id=kb.id,
                document_id=doc.id,
                status="queued",
            )
            db.add(job)
            await db.commit()
            res_job = await run_ingestion_job(
                db,
                job_id=job.id,
                file_bytes=doc_spec["content"].encode("utf-8"),
            )
            assert res_job.status == "completed", res_job.error_message
            if doc_spec.get("superseded"):
                doc.status = "superseded"
                await db.commit()

        # Run each query once with gate disabled at 0.0 to capture raw confidence, rank & citations
        for q in data["queries"]:
            hist = q.get("history") or []
            res = await run_rag_pipeline(
                db,
                tenant_id=tenant.id,
                knowledge_base_ids=[kb.id],
                query=q["query"],
                history_user_texts=hist,
                config=RagPipelineConfig(
                    top_k=top_k,
                    min_confidence=0.0,
                    enable_query_rewrite=bool(hist),
                ),
            )
            hit_files = [h.filename for h in res.hits]
            cit_files = [c["filename"] for c in res.citations]
            exp = q.get("expected_doc")
            rank = (hit_files.index(exp) + 1) if (exp and exp in hit_files) else None
            per_query.append(
                {
                    "id": q["id"],
                    "lang": q["lang"],
                    "answerable": bool(q["answerable"]),
                    "expected_doc": exp,
                    "top_hit": hit_files[0] if hit_files else None,
                    "citation_match": bool(exp and exp in cit_files),
                    "rank": rank,
                    "confidence": float(res.confidence),
                }
            )

    await engine.dispose()

    answerable = [r for r in per_query if r["answerable"]]
    unanswerable = [r for r in per_query if not r["answerable"]]
    recall_at_1 = sum(1 for r in answerable if r["rank"] == 1) / max(1, len(answerable))
    recall_at_k = sum(1 for r in answerable if r["rank"] is not None) / max(1, len(answerable))
    mrr = sum((1.0 / r["rank"]) for r in answerable if r["rank"] is not None) / max(1, len(answerable))
    citation_accuracy = sum(1 for r in answerable if r["citation_match"]) / max(1, len(answerable))

    sweep: list[dict[str, Any]] = []
    for thr in thresholds:
        tp_refuse = sum(1 for r in unanswerable if r["confidence"] < thr)
        fp_refuse = sum(1 for r in answerable if r["confidence"] < thr)
        fn_refuse = sum(1 for r in unanswerable if r["confidence"] >= thr)
        tn_answer = sum(1 for r in answerable if r["confidence"] >= thr)
        ref_prec = tp_refuse / max(1, tp_refuse + fp_refuse)
        ref_rec = tp_refuse / max(1, tp_refuse + fn_refuse)
        ref_f1 = (2 * ref_prec * ref_rec / (ref_prec + ref_rec)) if (ref_prec + ref_rec) > 0 else 0.0
        acc = (tp_refuse + tn_answer) / max(1, len(per_query))
        sweep.append(
            {
                "min_confidence": thr,
                "refusal_precision": round(ref_prec, 4),
                "refusal_recall": round(ref_rec, 4),
                "refusal_f1": round(ref_f1, 4),
                "decision_accuracy": round(acc, 4),
                "false_refusals": fp_refuse,
                "missed_refusals": fn_refuse,
            }
        )

    return {
        "total_queries": len(per_query),
        "answerable_count": len(answerable),
        "unanswerable_count": len(unanswerable),
        "recall_at_1": round(recall_at_1, 4),
        "recall_at_k": round(recall_at_k, 4),
        "mrr": round(mrr, 4),
        "citation_accuracy": round(citation_accuracy, 4),
        "threshold_sweep": sweep,
        "per_query": per_query,
    }


if __name__ == "__main__":
    out = asyncio.run(evaluate_rag_dataset())
    print(f"Queries: {out['total_queries']} (answerable={out['answerable_count']}, unanswerable={out['unanswerable_count']})")
    print(f"Recall@1={out['recall_at_1']:.4f}  Recall@4={out['recall_at_k']:.4f}  MRR={out['mrr']:.4f}")
    print("\nThreshold Sweep:")
    for row in out["threshold_sweep"]:
        print(
            f"  thr={row['min_confidence']:.2f}  acc={row['decision_accuracy']:.4f}  "
            f"ref_F1={row['refusal_f1']:.4f} (P={row['refusal_precision']:.2f}, R={row['refusal_recall']:.2f})  "
            f"false_ref={row['false_refusals']} missed_ref={row['missed_refusals']}"
        )
