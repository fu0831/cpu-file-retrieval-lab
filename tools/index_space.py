"""Report the build time and in-memory size of every index configuration.

The benchmark reports latency and recall but not how much memory an index
holds, so this helper rebuilds each configuration and counts the bytes of the
arrays that the index keeps alive.  Bytes are split into the structures that
belong to the index itself and the corpus matrix, which both indexes receive
as input and hold by reference.

    python tools/index_space.py > results/index-space.csv

Build time is not measured here; it comes from the benchmark JSONL so that every
number in the report has a single source.  The reported size counts the arrays
the index keeps alive (compressed codes are counted at their packed width).
"""

import json
import os
import sys
from pathlib import Path

# Mirror benchmark/runner.py so the build times are comparable.
for key in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS",
            "VECLIB_MAXIMUM_THREADS", "BLIS_NUM_THREADS"):
    os.environ[key] = os.environ.get("LAB_BLAS_THREADS", "1")

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from indexes.cluster import Index as ClusterIndex  # noqa: E402
from indexes.graph import Index as GraphIndex  # noqa: E402


def graph_bytes(index):
    links = sum(int(index.deg[layer].sum()) * 4 for layer in range(len(index.deg)))
    allocated = sum(int(block.nbytes) for block in index.neigh)
    return dict(used=links + int(index.levels.nbytes), allocated=allocated + int(index.levels.nbytes))


def cluster_bytes(index, vectors):
    codes = index.n * index.m * index.nbits / 8.0
    codebooks = float(index.codebooks.nbytes)
    centroids = float(index.centroids.nbytes)
    inverted = float(index.order.nbytes + index.starts.nbytes)
    return dict(used=int(codes + codebooks + centroids + inverted), allocated=int(codes + codebooks + centroids + inverted))


def main():
    vectors = np.load(ROOT / "data" / "documents.npy")
    corpus = int(vectors.nbytes)
    rows = []
    for label, cls, params in [
        ("graph", GraphIndex, dict(M=8, efConstruction=100)),
        ("graph", GraphIndex, dict(M=16, efConstruction=100)),
        ("graph", GraphIndex, dict(M=32, efConstruction=100)),
        ("graph", GraphIndex, dict(M=16, efConstruction=200)),
        ("cluster", ClusterIndex, dict(nlist=32, m=16, nbits=4)),
        ("cluster", ClusterIndex, dict(nlist=64, m=16, nbits=4)),
        ("cluster", ClusterIndex, dict(nlist=64, m=48, nbits=8)),
    ]:
        index = cls(vectors, **params)
        size = graph_bytes(index) if cls is GraphIndex else cluster_bytes(index, vectors)
        rows.append(dict(index=label, config=";".join(f"{k}={v}" for k, v in params.items()),
                         index_bytes=size["used"], allocated_bytes=size["allocated"],
                         corpus_bytes=corpus, total_bytes=size["used"] + corpus))
        print(json.dumps(rows[-1]), file=sys.stderr)
    head = ["index", "config", "index_bytes", "allocated_bytes", "corpus_bytes", "total_bytes"]
    print(",".join(head))
    for row in rows:
        print(",".join(str(row[key]) for key in head))


if __name__ == "__main__":
    main()
