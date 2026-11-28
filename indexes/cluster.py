"""IVF-PQ cluster index written from scratch with NumPy on the CPU.

Offline the index (1) runs k-means on the corpus to get `nlist` coarse
centroids, (2) subtracts the assigned centroid from every vector to obtain
residuals, (3) splits each residual into `m` sub-vectors and trains a small
k-means codebook with `2 ** nbits` entries per sub-space, and (4) stores one
`nbits`-wide code per sub-space plus an inverted list per coarse cluster.

Online the query is assigned to its `nprobe` closest coarse clusters, and for
each of them a distance look-up table between the query residual and every
codebook entry is built.  Summing `m` table look-ups per stored code gives the
approximate distance, so no full-precision vector is ever touched at query
time.

Parameters
----------
nlist : int
    Number of coarse clusters (inverted lists).
m : int
    Number of sub-quantizers; must divide the vector dimension.
nbits : int
    Bits per sub-quantizer code (``2 ** nbits`` codebook entries).
nprobe : int
    Number of inverted lists scanned at query time.
"""

import numpy as np


def _sq_l2(matrix, centers):
    """Squared L2 distances between every row of `matrix` and `centers`."""
    a = np.einsum("ij,ij->i", matrix, matrix)[:, None]
    b = np.einsum("ij,ij->i", centers, centers)[None, :]
    return np.maximum(a + b - 2.0 * (matrix @ centers.T), 0.0)


def _kmeans_pp(sample, k, rng):
    """k-means++ seeding on a small sample."""
    n = sample.shape[0]
    centers = np.empty((k, sample.shape[1]), dtype=np.float32)
    centers[0] = sample[int(rng.integers(n))]
    closest = _sq_l2(sample, centers[:1])[:, 0]
    for i in range(1, k):
        total = float(closest.sum())
        if total <= 0.0:
            centers[i] = sample[int(rng.integers(n))]
        else:
            probs = closest / total
            centers[i] = sample[int(rng.choice(n, p=probs))]
            closest = np.minimum(closest, _sq_l2(sample, centers[i : i + 1])[:, 0])
    return centers


def _kmeans(matrix, k, rng, iterations=12, sample_size=20000):
    """Lloyd's algorithm; seeding uses at most `sample_size` rows."""
    n = matrix.shape[0]
    k = max(1, min(int(k), n))
    if n > sample_size:
        sample = matrix[rng.choice(n, sample_size, replace=False)]
    else:
        sample = matrix
    centers = _kmeans_pp(sample, k, rng)
    labels = None
    for _ in range(int(iterations)):
        dist = _sq_l2(matrix, centers)
        labels = dist.argmin(axis=1)
        counts = np.bincount(labels, minlength=k).astype(np.float32)
        sums = np.zeros_like(centers)
        for dim in range(matrix.shape[1]):
            sums[:, dim] = np.bincount(labels, weights=matrix[:, dim], minlength=k)
        live = counts > 0
        centers[live] = sums[live] / counts[live, None]
    dist = _sq_l2(matrix, centers)
    labels = dist.argmin(axis=1)
    return centers, labels


class Index:
    def __init__(self, vectors, nlist=64, m=16, nbits=4, seed=42, iterations=12):
        """Build once from N x 384 normalized float32 vectors."""
        data = np.ascontiguousarray(vectors, dtype=np.float32)
        if data.ndim != 2:
            raise ValueError("vectors must be a 2-D array")
        self.n, self.dim = data.shape
        self.nlist = max(1, int(nlist))
        self.m = max(1, int(m))
        self.nbits = int(nbits)
        if self.dim % self.m:
            raise ValueError("m must divide the vector dimension")
        self.sub = self.dim // self.m
        self.ksub = 1 << self.nbits
        rng = np.random.default_rng(int(seed))

        # 1. coarse clustering (the inverted lists).
        self.centroids, labels = _kmeans(data, self.nlist, rng, iterations)

        # 2. residual vectors, 3. per sub-space product quantizer.
        residual = data - self.centroids[labels]
        self.codebooks = np.empty((self.m, self.ksub, self.sub), dtype=np.float32)
        for part in range(self.m):
            block = residual[:, part * self.sub : (part + 1) * self.sub]
            centers, _ = _kmeans(block, self.ksub, rng, max(6, iterations // 2))
            self.codebooks[part] = centers

        # 4. encode every residual into m codes and group by inverted list.
        self.codes = np.empty((self.n, self.m), dtype=np.uint8)
        for part in range(self.m):
            block = residual[:, part * self.sub : (part + 1) * self.sub]
            table = np.empty((self.n, self.ksub), dtype=np.float32)
            for code in range(self.ksub):
                diff = block - self.codebooks[part, code]
                table[:, code] = np.einsum("ij,ij->i", diff, diff)
            self.codes[:, part] = table.argmin(axis=1).astype(np.uint8)
        self.labels = labels.astype(np.int32)
        self.order = np.argsort(self.labels, kind="stable")
        self.counts = np.bincount(self.labels, minlength=self.nlist)
        self.starts = np.concatenate(([0], np.cumsum(self.counts))).astype(np.int64)

    # ----------------------------------------------------------------- search
    def _lut(self, residual):
        """Distance look-up table: (m, 2 ** nbits) squared distances."""
        table = np.empty((self.m, self.ksub), dtype=np.float32)
        for part in range(self.m):
            target = residual[part * self.sub : (part + 1) * self.sub]
            diff = self.codebooks[part] - target
            table[part] = np.einsum("ij,ij->i", diff, diff)
        return table

    def search(self, query, k, nprobe=4):
        """Return at most k distinct chunk row IDs ranked from best to worst."""
        k = int(k)
        if k <= 0 or self.n == 0:
            return []
        k = min(k, self.n)
        vector = np.asarray(query, dtype=np.float32).reshape(-1)
        probes = max(1, min(int(nprobe), self.nlist))
        # Rank the coarse clusters by distance to the query.
        coarse = np.einsum("ij,ij->i", self.centroids - vector, self.centroids - vector)
        if probes < self.nlist:
            picked = np.argpartition(coarse, probes - 1)[:probes]
        else:
            picked = np.arange(self.nlist)
        picked = picked[np.argsort(coarse[picked], kind="stable")]

        rows = np.arange(self.m)
        distances = []
        ids = []
        for cluster in picked:
            start, end = int(self.starts[cluster]), int(self.starts[cluster + 1])
            if end <= start:
                continue
            members = self.order[start:end]
            codes = self.codes[members]
            lut = self._lut(vector - self.centroids[cluster])
            distances.append(lut[rows[None, :], codes].sum(axis=1))
            ids.append(members)
        if not distances:
            return []
        distance = np.concatenate(distances) if len(distances) > 1 else distances[0]
        ident = np.concatenate(ids) if len(ids) > 1 else ids[0]
        if k < distance.size:
            top = np.argpartition(distance, k - 1)[:k]
        else:
            top = np.arange(distance.size)
        top = top[np.argsort(distance[top], kind="stable")]
        return [int(i) for i in ident[top]]
