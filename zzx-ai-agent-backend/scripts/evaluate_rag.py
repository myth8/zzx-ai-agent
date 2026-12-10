"""Deterministic retrieval evaluation for the current Chroma/BM25/RRF/Reranker stack.

Examples:
    python scripts/evaluate_rag.py --limit 5
    python scripts/evaluate_rag.py --no-reranker --out /tmp/rag-eval.json
"""
from __future__ import annotations

import argparse
import json
import math
import shutil
import statistics
import sys
import tempfile
import time
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import app.llm.rag as rag  # noqa: E402
from app.llm.rag import RAGEngine, load_and_split_documents  # noqa: E402


def percentile(values, ratio: float):
    if not values:
        return None
    ordered = sorted(values)
    index = min(len(ordered) - 1, max(0, math.ceil(len(ordered) * ratio) - 1))
    return ordered[index]


def rank_metrics(ranked_ids, gold_ids, k: int):
    top = list(ranked_ids)[:k]
    hits = [1 if chunk_id in gold_ids else 0 for chunk_id in top]
    relevant = sum(hits)
    hit = 1.0 if relevant else 0.0
    recall = relevant / len(gold_ids) if gold_ids else None
    rr = next((1.0 / (index + 1) for index, value in enumerate(hits) if value), 0.0)
    dcg = sum(1.0 / math.log2(index + 2) for index, value in enumerate(hits) if value)
    idcg = sum(1.0 / math.log2(index + 2) for index in range(min(len(gold_ids), k)))
    ndcg = dcg / idcg if idcg else 0.0
    return {
        "hit": hit,
        "recall": recall,
        "mrr": rr,
        "ndcg": ndcg,
        "hits": relevant,
        "retrieved": len(top),
    }


def build_gold(dataset_row, chunks):
    sources = set(dataset_row.get("expected_sources") or [])
    terms = [str(term).lower() for term in dataset_row.get("expected_section_terms") or []]
    gold = []
    for chunk in chunks:
        if chunk.metadata.get("source") not in sources:
            continue
        text = f"{chunk.metadata.get('section_title') or ''}\n{chunk.page_content}".lower()
        if not terms or any(term in text for term in terms):
            gold.append(chunk.metadata.get("chunk_id"))
    if not gold and sources:
        # A broad query may not contain a exact section term. Fall back to all
        # chunks from the expected source(s) rather than silently losing gold.
        gold = [
            chunk.metadata.get("chunk_id")
            for chunk in chunks
            if chunk.metadata.get("source") in sources
        ]
    return [chunk_id for chunk_id in gold if chunk_id]


def evaluate_row(engine, row, chunks, use_reranker=True):
    gold = build_gold(row, chunks)
    started = time.perf_counter()
    result = engine.retrieve(row["query"], top_k=10, use_reranker=use_reranker)
    wall_ms = int((time.perf_counter() - started) * 1000)
    stage_results = {}
    for stage in ("vector", "bm25", "fused", "reranked"):
        ranked = result.get(stage) or []
        stage_results[stage] = [
            {
                "chunk_id": item.get("chunk_id"),
                "source": item.get("source"),
                "section_title": item.get("section_title"),
                "rank": item.get("rank"),
                "score": item.get("score"),
            }
            for item in ranked
        ]
    metrics = {}
    if row.get("answerable") and gold:
        for stage in ("vector", "bm25", "fused", "reranked"):
            ids = [item["chunk_id"] for item in stage_results[stage]]
            metrics[stage] = {
                f"@{k}": rank_metrics(ids, set(gold), k)
                for k in (1, 3, 5, 10)
            }
    return {
        "id": row["id"],
        "query": row["query"],
        "category": row["category"],
        "answerable": bool(row.get("answerable")),
        "difficulty": row.get("difficulty"),
        "gold_chunk_ids": gold,
        "metadata_filter": result.get("metadata_filter", []),
        "stages": stage_results,
        "metrics": metrics,
        "timings_ms": {**result.get("timings_ms", {}), "wall": wall_ms},
    }


def _stage_summary(rows):
    summary = {}
    for stage in ("vector", "bm25", "fused", "reranked"):
        summary[stage] = {}
        for k in (1, 3, 5, 10):
            values = [
                row["metrics"][stage][f"@{k}"]
                for row in rows
                if row.get("answerable") and row.get("metrics", {}).get(stage, {}).get(f"@{k}")
            ]
            values = [value for value in values if value.get("recall") is not None]
            if not values:
                continue
            summary[stage][f"@{k}"] = {
                "queries": len(values),
                "hit_rate": round(sum(v["hit"] for v in values) / len(values), 4),
                "recall": round(statistics.mean(v["recall"] for v in values), 4),
                "mrr": round(statistics.mean(v["mrr"] for v in values), 4),
                "ndcg": round(statistics.mean(v["ndcg"] for v in values), 4),
            }
    return summary


def aggregate(rows):
    summary = _stage_summary(rows)
    by_category = {}
    for category in sorted({row["category"] for row in rows}):
        subset = [row for row in rows if row["category"] == category]
        category_summary = _stage_summary(subset)
        by_category[category] = {
            "queries": len(subset),
            "answerable": sum(1 for row in subset if row["answerable"]),
            "reranked@5": category_summary.get("reranked", {}).get("@5"),
        }
    timings = [row["timings_ms"].get("total", 0) for row in rows]
    wall = [row["timings_ms"].get("wall", 0) for row in rows]
    return {
        "answerable_queries": sum(1 for row in rows if row["answerable"]),
        "unanswerable_queries": sum(1 for row in rows if not row["answerable"]),
        "by_stage": summary,
        "by_category": by_category,
        "latency_ms": {
            "p50": percentile(timings, 0.5),
            "p95": percentile(timings, 0.95),
            "max": max(timings) if timings else None,
            "wall_p50": percentile(wall, 0.5),
            "wall_p95": percentile(wall, 0.95),
        },
    }


def write_report(path, dataset, summary, rows):
    lines = [
        "# RAG 检索评测结果",
        "",
        f"- 数据集：`{dataset.get('name', 'unknown')}`",
        f"- Queries：{len(rows)}",
        f"- Answerable：{summary['answerable_queries']}",
        f"- Unanswerable：{summary['unanswerable_queries']}",
        "",
        "## 分阶段检索指标",
        "",
        "| 阶段 | K | Hit@K | Recall@K | MRR@K | nDCG@K |",
        "|---|---:|---:|---:|---:|---:|",
    ]
    for stage, values in summary["by_stage"].items():
        for k, metric in values.items():
            lines.append(
                f"| {stage} | {k} | {metric['hit_rate']:.4f} | "
                f"{metric['recall']:.4f} | {metric['mrr']:.4f} | {metric['ndcg']:.4f} |"
            )
    lines += [
        "",
        "## 延迟",
        "",
        f"- retrieval p50：{summary['latency_ms']['p50']} ms",
        f"- retrieval p95：{summary['latency_ms']['p95']} ms",
        f"- end-to-end p50：{summary['latency_ms']['wall_p50']} ms",
        f"- end-to-end p95：{summary['latency_ms']['wall_p95']} ms",
        "",
        "## 分类型",
        "",
        "| 类型 | Query 数 | 可回答 | reranked@5 |",
        "|---|---:|---:|---|",
    ]
    for category, value in summary["by_category"].items():
        metric = value.get("reranked@5")
        rendered = "-" if metric is None else f"R {metric['recall']:.4f} / nDCG {metric['ndcg']:.4f}"
        lines.append(f"| {category} | {value['queries']} | {value['answerable']} | {rendered} |")
    lines += ["", "## 原始数据", "", f"JSON: `{path.with_suffix('.json')}`"]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--dataset", default=str(ROOT.parent / "docs" / "dev" / "rag-eval-dataset.json"))
    parser.add_argument("--documents", default=str(ROOT / "documents"))
    parser.add_argument("--out", default=str(ROOT.parent / "docs" / "dev" / "rag-eval-result.json"))
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument("--no-reranker", action="store_true")
    parser.add_argument("--no-warmup", action="store_true")
    parser.add_argument("--bm25-tokenizer", choices=("char_ngram", "jieba", "whitespace"), default=None)
    parser.add_argument("--fusion-top-k", type=int, default=None)
    parser.add_argument("--vector-weight", type=float, default=None)
    parser.add_argument("--bm25-weight", type=float, default=None)
    parser.add_argument("--metadata-filter-min-chunks", type=int, default=None)
    parser.add_argument("--rerank-candidate-k", type=int, default=None)
    parser.add_argument("--keep-chroma", action="store_true")
    args = parser.parse_args()

    if args.bm25_tokenizer:
        rag.BM25_TOKENIZER = args.bm25_tokenizer
    if args.fusion_top_k is not None:
        rag.FUSION_TOP_K = args.fusion_top_k
    if args.vector_weight is not None:
        rag.RRF_VECTOR_WEIGHT = args.vector_weight
    if args.bm25_weight is not None:
        rag.RRF_BM25_WEIGHT = args.bm25_weight
    if args.metadata_filter_min_chunks is not None:
        rag.METADATA_FILTER_MIN_CHUNKS = args.metadata_filter_min_chunks
    if args.rerank_candidate_k is not None:
        rag.RERANK_CANDIDATE_K = args.rerank_candidate_k

    dataset = json.loads(Path(args.dataset).read_text(encoding="utf-8"))
    rows = dataset["queries"][: args.limit] if args.limit else dataset["queries"]
    chroma_dir = Path(tempfile.mkdtemp(prefix="zzx-rag-eval-"))
    try:
        print(f"Loading evaluation index: documents={args.documents} chroma={chroma_dir}", flush=True)
        chunks = load_and_split_documents(args.documents)
        engine = RAGEngine(documents_dir=args.documents, chroma_dir=str(chroma_dir))
        warmup_ok = False
        if not args.no_reranker and not args.no_warmup:
            warmup_ok = engine.warmup()
            print(f"Reranker warmup: {warmup_ok}", flush=True)
        results = []
        for index, row in enumerate(rows, 1):
            print(f"[{index}/{len(rows)}] {row['id']} {row['query'][:40]}", flush=True)
            results.append(evaluate_row(engine, row, chunks, use_reranker=not args.no_reranker))
        summary = aggregate(results)
        payload = {
            "dataset": {key: value for key, value in dataset.items() if key != "queries"},
            "parameters": {
                "documents": args.documents,
                "use_reranker": not args.no_reranker,
                "warmup": warmup_ok,
                "bm25_tokenizer": rag.BM25_TOKENIZER,
                "fusion_top_k": rag.FUSION_TOP_K,
                "vector_weight": rag.RRF_VECTOR_WEIGHT,
                "bm25_weight": rag.RRF_BM25_WEIGHT,
                "metadata_filter_min_chunks": rag.METADATA_FILTER_MIN_CHUNKS,
                "rerank_candidate_k": rag.RERANK_CANDIDATE_K,
                "top_k": 10,
            },
            "summary": summary,
            "results": results,
        }
        out = Path(args.out)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        write_report(out.with_suffix(".md"), dataset, summary, results)
        print(json.dumps(summary, ensure_ascii=False, indent=2))
        print(f"Saved: {out}")
    finally:
        if not args.keep_chroma:
            shutil.rmtree(chroma_dir, ignore_errors=True)


if __name__ == "__main__":
    main()
