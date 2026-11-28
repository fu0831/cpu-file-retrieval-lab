"""Explain why file Hit@5 barely moves while chunk Recall@10 changes.

For every configuration this script replays the 50 chunk IDs the workflow
requests and measures, per query:

* ``recall10``  - overlap with the exhaustive top-10 chunks,
* ``files``     - how many distinct files those 50 chunks touch,
* ``pool_hit``  - whether any relevant file is among those files at all,
* ``hit5``      - whether a relevant file is in the first five deduplicated files.

``pool_hit`` isolates the retrieval stage from the de-duplication and
top-5 ordering, which is what the workflow finally scores.

    python tools/file_level.py > results/file-level.csv
"""

import json
import os
import sys
from collections import defaultdict
from pathlib import Path

for key in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS",
            "VECLIB_MAXIMUM_THREADS", "BLIS_NUM_THREADS"):
    os.environ[key] = os.environ.get("LAB_BLAS_THREADS", "1")

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from indexes.cluster import Index as ClusterIndex  # noqa: E402
from indexes.exact import Index as ExactIndex  # noqa: E402
from indexes.graph import Index as GraphIndex  # noqa: E402

DATA = ROOT / "data"


def rows(name):
    return [json.loads(line) for line in (DATA / name).read_text(encoding="utf8").splitlines()]


def rank_files(chunks, ids):
    seen = {}
    for chunk in ids:
        seen.setdefault(chunks[chunk]["file"], chunk)
    return list(seen)[:5]


def evaluate(index, params, queries, vectors, chunks, qrels, exact, split_ids):
    stats = defaultdict(float)
    for i in split_ids:
        found = list(index.search(vectors[i], 50, **params))
        qid = queries[i]["id"]
        relevant = qrels[qid]
        files = [chunks[j]["file"] for j in found]
        top5 = rank_files(chunks, found)
        stats["queries"] += 1
        stats["recall10"] += len(set(found[:10]) & set(exact[i, :10].tolist())) / 10
        stats["files"] += len(set(files))
        stats["pool_hit"] += float(any(name in relevant for name in set(files)))
        stats["hit5"] += float(any(name in relevant for name in top5))
    result = {name: stats[name] / stats["queries"] for name in ("recall10", "files", "pool_hit", "hit5")}
    result["queries"] = stats["queries"]
    return result


def main():
    vectors = np.load(DATA / "documents.npy")
    queries_vector = np.load(DATA / "questions.npy")
    exact = np.load(DATA / "exact_top50.npy")
    queries, chunks = rows("questions.jsonl"), rows("chunks.jsonl")
    qrels = defaultdict(dict)
    for row in rows("test.jsonl"):
        if row["score"] > 0:
            qrels[row["query-id"]][row["corpus-id"]] = row["score"]
    splits = {
        "dev": [i for i, row in enumerate(queries) if int(row["id"]) % 5 == 0],
        "test": [i for i, row in enumerate(queries) if int(row["id"]) % 5 != 0],
    }
    configs = [
        ("exact", ExactIndex, {}, {}),
        ("graph", GraphIndex, dict(M=16, efConstruction=100), dict(efSearch=64)),
        ("graph", GraphIndex, dict(M=16, efConstruction=100), dict(efSearch=256)),
        ("cluster", ClusterIndex, dict(nlist=64, m=16, nbits=4), dict(nprobe=8)),
        ("cluster", ClusterIndex, dict(nlist=64, m=48, nbits=8), dict(nprobe=4)),
        ("cluster", ClusterIndex, dict(nlist=64, m=48, nbits=8), dict(nprobe=8)),
    ]
    head = ["split", "index", "config", "search", "queries", "recall10", "files", "pool_hit", "hit5"]
    print(",".join(head))
    for label, cls, build, search in configs:
        index = cls(vectors, **build)
        for split, split_ids in splits.items():
            result = evaluate(index, search, queries, queries_vector, chunks, qrels, exact, split_ids)
            row = dict(split=split, index=label,
                       config=";".join(f"{k}={v}" for k, v in build.items()) or "-",
                       search=";".join(f"{k}={v}" for k, v in search.items()) or "-",
                       queries=int(result["queries"]), recall10=round(result["recall10"], 3),
                       files=round(result["files"], 1), pool_hit=round(result["pool_hit"], 3),
                       hit5=round(result["hit5"], 3))
            print(",".join(str(row[key]) for key in head))


if __name__ == "__main__":
    main()
