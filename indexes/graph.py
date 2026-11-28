"""HNSW graph index written from scratch with NumPy on the CPU.

The index keeps one navigable small-world graph per layer. Node levels are
drawn from the geometric distribution used by the original HNSW paper, so the
upper layers act as cheap express lanes while layer 0 holds the whole data
set. Inner products are used as the similarity measure because the corpus
vectors are unit length, i.e. ``cos`` and ``-l2/2`` rank identically.

Parameters
----------
M : int
    Neighbours kept per node above layer 0 (layer 0 keeps ``2 * M``).
efConstruction : int
    Candidate list size used while inserting a node; larger means a better
    connected graph and a slower build.
efSearch : int
    Candidate list size used while querying; larger means higher recall and
    more distance evaluations per query.
"""

import heapq

import numpy as np


class Index:
    def __init__(self, vectors, M=16, efConstruction=100, seed=42):
        """Build once from N x 384 normalized float32 vectors."""
        data = np.ascontiguousarray(vectors, dtype=np.float32)
        if data.ndim != 2:
            raise ValueError("vectors must be a 2-D array")
        self.vectors = data
        self.n, self.dim = data.shape
        self.M = max(2, int(M))
        self.M0 = 2 * self.M
        self.ef_construction = max(self.M, int(efConstruction))

        rng = np.random.default_rng(int(seed))
        # HNSW level sampling: exponential decay controlled by M.
        levels = np.floor(-np.log(rng.random(self.n)) * (1.0 / np.log(self.M)))
        self.levels = levels.astype(np.int32)
        self.top = int(self.levels.max()) if self.n else -1

        # One dense (n, width) block per layer keeps neighbour lookups O(1).
        self.neigh = []
        self.deg = []
        for layer in range(max(self.top, 0) + 1):
            width = self.M0 if layer == 0 else self.M
            self.neigh.append(np.full((self.n, width), -1, dtype=np.int32))
            self.deg.append(np.zeros(self.n, dtype=np.int32))

        self.entry = 0
        for node in range(self.n):
            self._insert(node, int(self.levels[node]))

    # ------------------------------------------------------------------ build
    def _insert(self, node, level):
        if node == 0:
            return
        query = self.vectors[node]
        entry = self.entry
        # Fast descent through the layers that cannot contain this node.
        for layer in range(self.top, level, -1):
            entry = self._greedy(query, entry, layer)

        entries = [entry]
        for layer in range(min(level, self.top), -1, -1):
            budget = self.M0 if layer == 0 else self.M
            found = self._search_layer(query, entries, self.ef_construction, layer)
            candidates = [(score, other) for score, other in found if other != node]
            candidates.sort(key=lambda item: (-item[0], item[1]))
            chosen = self._select(candidates, budget)
            for other in chosen:
                self._connect(layer, node, other)
            if candidates:
                entries = [other for _, other in candidates]
        # A node taller than the current graph becomes the new entry point.
        if level > self.top:
            self.top = level
            self.entry = node

    def _connect(self, layer, a, b):
        """Add the undirected edge a-b, pruning an overfull neighbour list."""
        if a == b:
            return
        neigh = self.neigh[layer]
        deg = self.deg[layer]
        width = neigh.shape[1]
        # a -> b
        if deg[a] < width:
            neigh[a, deg[a]] = b
            deg[a] += 1
        else:
            self._rewrite(layer, a, list(neigh[a].tolist()) + [b])
        # b -> a
        if deg[b] < width:
            neigh[b, deg[b]] = a
            deg[b] += 1
        else:
            self._rewrite(layer, b, list(neigh[b].tolist()) + [a])

    def _rewrite(self, layer, node, ids):
        """Re-select the best `width` neighbours for `node`."""
        neigh = self.neigh[layer]
        deg = self.deg[layer]
        width = neigh.shape[1]
        vec = self.vectors[node]
        scores = (self.vectors[np.asarray(ids, dtype=np.int64)] @ vec).tolist()
        cand = sorted(zip(scores, ids), key=lambda item: (-item[0], item[1]))
        keep = self._select(cand, width)
        neigh[node, : len(keep)] = keep
        deg[node] = len(keep)

    def _select(self, candidates, budget):
        """Diversity heuristic (HNSW Algorithm 4) over score-sorted candidates."""
        if len(candidates) <= budget:
            return [other for _, other in candidates]
        chosen = []
        vectors = self.vectors
        for score, other in candidates:
            if len(chosen) >= budget:
                break
            if chosen and float((vectors[chosen] @ vectors[other]).max()) >= score:
                continue
            chosen.append(other)
        return chosen

    def _greedy(self, query, entry, layer):
        """Beam width 1 descent used while crossing the upper layers."""
        neigh = self.neigh[layer]
        deg = self.deg[layer]
        vectors = self.vectors
        best_score = float(vectors[entry] @ query)
        best = entry
        while True:
            count = int(deg[best])
            if count == 0:
                return best
            ids = neigh[best, :count]
            scores = vectors[ids] @ query
            pick = int(np.argmax(scores))
            if float(scores[pick]) <= best_score:
                return best
            best_score = float(scores[pick])
            best = int(ids[pick])

    def _search_layer(self, query, entries, budget, layer):
        """Best-first traversal returning the `budget` closest nodes seen."""
        neigh = self.neigh[layer]
        deg = self.deg[layer]
        vectors = self.vectors
        budget = max(1, int(budget))
        visited = np.zeros(self.n, dtype=bool)
        candidates = []  # min-heap on -score: best first
        results = []  # min-heap on score: worst on top
        ids = np.asarray(entries, dtype=np.int64)
        first = (vectors[ids] @ query).tolist()
        for score, node in zip(first, ids.tolist()):
            if visited[node]:
                continue
            visited[node] = True
            heapq.heappush(candidates, (-score, node))
            heapq.heappush(results, (score, node))
        while len(results) > budget:
            heapq.heappop(results)
        while candidates:
            negative, node = heapq.heappop(candidates)
            if -negative < results[0][0]:
                break  # nothing still queued can improve the result list
            count = int(deg[node])
            if count == 0:
                continue
            neighbours = neigh[node, :count]
            fresh = neighbours[~visited[neighbours]]
            if fresh.size == 0:
                continue
            visited[fresh] = True
            scores = (vectors[fresh] @ query).tolist()
            worst = results[0][0]
            for score, other in zip(scores, fresh.tolist()):
                if len(results) < budget or score > worst:
                    heapq.heappush(candidates, (-score, other))
                    heapq.heappush(results, (score, other))
                    if len(results) > budget:
                        heapq.heappop(results)
                    worst = results[0][0]
        return list(results)

    # ----------------------------------------------------------------- search
    def search(self, query, k, efSearch=128):
        """Return at most k distinct chunk row IDs ranked from best to worst."""
        k = int(k)
        if k <= 0 or self.n == 0:
            return []
        k = min(k, self.n)
        vector = np.asarray(query, dtype=np.float32).reshape(-1)
        budget = max(int(efSearch), k)
        entry = self.entry
        for layer in range(self.top, 0, -1):
            entry = self._greedy(vector, entry, layer)
        found = self._search_layer(vector, [entry], budget, 0)
        found.sort(key=lambda item: (-item[0], item[1]))
        return [other for _, other in found[:k]]
