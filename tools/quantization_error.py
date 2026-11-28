"""Quantify how much a product quantizer distorts chunk distances.

The chunk level Recall@10 of the IVF-PQ index is limited by quantization, not
by how many inverted lists are probed.  This script measures the two numbers
that explain it:

* the reconstruction error of the residual codes, and
* the gap between the exhaustive rank-10 and rank-11 chunk of each query.

    python tools/quantization_error.py
"""

import json
import os
import sys
from pathlib import Path

for key in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS",
            "VECLIB_MAXIMUM_THREADS", "BLIS_NUM_THREADS"):
    os.environ[key] = os.environ.get("LAB_BLAS_THREADS", "1")

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from indexes.cluster import Index  # noqa: E402

DATA = ROOT / "data"


def main():
    vectors = np.load(DATA / "documents.npy")
    questions = np.load(DATA / "questions.npy")
    with (DATA / "chunks.jsonl").open(encoding="utf8") as handle:
        files = [json.loads(line)["file"] for line in handle]
    chunks = len(files)
    rows = [("chunks", chunks), ("files", len(set(files))), ("dims", vectors.shape[1])]

    scores = vectors @ questions.T
    order = np.argsort(-scores, axis=0)
    top = np.take_along_axis(scores, order, axis=0)
    gap = top[9] - top[10]
    rows.append(("gap10_11_mean", round(float(gap.mean()), 4)))
    rows.append(("gap10_11_median", round(float(np.median(gap)), 4)))
    rows.append(("gap10_11_min", round(float(gap.min()), 4)))
    rows.append(("gap10_11_max", round(float(gap.max()), 4)))

    pairs = vectors[:400]
    mean_sq = float((((pairs[:, None, :] - pairs[None, :, :]) ** 2).sum(-1)).mean())
    rows.append(("pair_distance", round(mean_sq, 3)))

    for m, nbits in ((16, 4), (48, 8)):
        index = Index(vectors, nlist=64, m=m, nbits=nbits)
        residual = vectors - index.centroids[index.labels]
        recon = np.empty_like(vectors)
        for part in range(index.m):
            block = slice(part * index.sub, (part + 1) * index.sub)
            recon[:, block] = index.codebooks[part][index.codes[:, part]]
        code_error = float(((residual - recon) ** 2).sum(1).mean())
        rows.append((f"pq_error_m{m}b{nbits}", round(code_error, 3)))
        rows.append((f"code_bytes_m{m}b{nbits}", int(index.n * m * nbits / 8)))

    print("metric,value")
    for name, value in rows:
        print(f"{name},{value}")


if __name__ == "__main__":
    main()
