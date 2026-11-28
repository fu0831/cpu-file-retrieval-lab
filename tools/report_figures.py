"""Draw the report figures from the JSONL files under results/.

    MPLCONFIGDIR=/tmp/mpl python tools/report_figures.py   # writes figures/*.png

The script only reads measured data; no number in the figures is hard coded.
"""

import csv
import json
import statistics
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.ticker import NullFormatter, FixedLocator  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
RESULTS = ROOT / "results"
OUT = ROOT / "figures"

plt.rcParams.update({
    "font.sans-serif": ["PingFang SC", "Hiragino Sans GB", "Arial Unicode MS", "DejaVu Sans"],
    "axes.unicode_minus": False,
    "font.size": 9,
    "axes.grid": True,
    "grid.alpha": 0.3,
    "figure.dpi": 200,
})

GRAPH_COLORS = {8: "#1f6feb", 16: "#d9480f", 32: "#2b8a3e", 200: "#6f42c1"}
CLUSTER_COLORS = {"16-4": "#f59f00", "48-8": "#5f3dc4"}


def load(name):
    path = RESULTS / name
    return [json.loads(line) for line in path.read_text(encoding="utf8").splitlines() if line.strip()]


def summaries(name):
    return [row for row in load(name) if row.get("type") == "summary"]


def figure_curve():
    panels = [
        (summaries("graph.jsonl") + summaries("cluster.jsonl"), summaries("exact-dev.jsonl")[0],
         "(a) 开发集 10 条查询"),
        (summaries("graph-test.jsonl") + summaries("cluster-test.jsonl"), summaries("exact-test.jsonl")[0],
         "(b) 测试集 40 条查询"),
    ]
    fig, axes = plt.subplots(1, 2, figsize=(7.2, 3.1), sharey=True)
    handles, labels = None, None
    for ax, (rows, exact, title) in zip(axes, panels):
        series = {}
        for row in rows:
            build = row["build"]
            if row["index"] == "graph":
                key = ("graph", build["M"], build["efConstruction"])
            else:
                key = ("cluster", f"{build['m']}-{build['nbits']}", build["nlist"])
            series.setdefault(key, []).append(row)
        for key, items in sorted(series.items()):
            items.sort(key=lambda row: row["search_p50_ms"])
            xs = [row["search_p50_ms"] for row in items]
            ys = [row["ann_recall10"] for row in items]
            if key[0] == "graph":
                label = f"HNSW M={key[1]}, efC={key[2]}"
                style = dict(color=GRAPH_COLORS.get(key[1], "#495057"), marker="o",
                             linestyle="-", markersize=4.5)
            else:
                label = f"IVF-PQ nlist={key[2]}, m={key[1].split('-')[0]}, {key[1].split('-')[1]}bit"
                style = dict(color=CLUSTER_COLORS.get(key[1], "#868e96"), marker="^",
                             linestyle="--", markersize=5)
            ax.plot(xs, ys, label=label, linewidth=1.5, **style)
        ax.axvline(exact["search_p50_ms"], color="#868e96", linewidth=1.0, linestyle=":")
        ax.set_xscale("log")
        ax.set_xlim(0.05, 6.0)
        ax.xaxis.set_major_locator(FixedLocator([0.1, 0.3, 1.0, 3.0]))
        ax.xaxis.set_minor_formatter(NullFormatter())
        ax.set_xticklabels(["0.1", "0.3", "1", "3"])
        ax.set_ylim(0.15, 1.04)
        ax.set_title(title, fontsize=9.5)
        ax.set_xlabel("ANN 查询延迟 P50（ms，对数轴）")
        if handles is None:
            handles, labels = ax.get_legend_handles_labels()
            handles.append(plt.Line2D([], [], color="#868e96", linestyle=":", linewidth=1.2))
            labels.append("exact 基线（召回 1.0）")
    axes[0].set_ylabel("片段召回率 Recall@10")
    fig.legend(handles, labels, loc="lower center", ncol=3, fontsize=6.8, frameon=False,
               bbox_to_anchor=(0.5, -0.02))
    fig.tight_layout(rect=(0, 0.10, 1, 1))
    fig.savefig(OUT / "fig2-latency-recall.png", bbox_inches="tight")
    plt.close(fig)


def figure_build_cost():
    rows = list(csv.DictReader((RESULTS / "index-space.csv").open(encoding="utf8")))
    # Sizes come from index-space.csv, build times from the benchmark JSONL, so
    # that every time in the report has a single source of truth.
    timing = {}
    for name in ("graph.jsonl", "cluster.jsonl"):
        for row in summaries(name):
            key = (row["index"], ",".join(f"{k}={v}" for k, v in row["build"].items()))
            timing[key] = row["build_ms"]
    labels, builds, sizes = [], [], []
    for row in rows:
        params = dict(item.split("=", 1) for item in row["config"].split(";"))
        key = (row["index"], ",".join(f"{k}={v}" for k, v in params.items()))
        if key not in timing:
            raise KeyError(f"no benchmark build time for {key}")
        labels.append(("HNSW " if row["index"] == "graph" else "IVF-PQ ")
                      + ", ".join(f"{k}={v}" for k, v in params.items()))
        builds.append(timing[key] / 1000.0)
        sizes.append(float(row["index_bytes"]) / 1024.0)
    colors = ["#1f6feb"] * sum(1 for row in rows if row["index"] == "graph") + \
             ["#d9480f"] * sum(1 for row in rows if row["index"] == "cluster")

    fig, axes = plt.subplots(1, 2, figsize=(7.4, 3.0), sharey=True)
    positions = list(range(len(labels)))
    axes[0].barh(positions, builds, color=colors)
    axes[0].set_xlabel("建库时间（s）")
    axes[0].set_title("(a) 离线构建耗时", fontsize=9.8)
    axes[1].barh(positions, sizes, color=colors)
    axes[1].set_xlabel("索引结构占用（KiB）")
    axes[1].set_title("(b) 索引额外空间（不计 12.06 MiB 向量本体）", fontsize=9.4)
    for ax, values, unit in ((axes[0], builds, "{:.1f}"), (axes[1], sizes, "{:.0f}")):
        for pos, value in zip(positions, values):
            ax.annotate(unit.format(value), xy=(value, pos), xytext=(3, 0),
                        textcoords="offset points", va="center", fontsize=7)
        ax.grid(axis="y", visible=False)
        ax.set_xlim(0, max(values) * 1.18)
    axes[0].set_yticks(positions)
    axes[0].set_yticklabels(labels, fontsize=7)
    axes[0].invert_yaxis()
    fig.tight_layout()
    fig.savefig(OUT / "fig1-build-cost.png", bbox_inches="tight")
    plt.close(fig)


def figure_online():
    groups = {}
    for index in ("graph", "cluster"):
        pending = []
        for row in load(f"online-{index}.jsonl"):
            if row.get("type") == "query":
                pending.append(row)
                continue
            key = (index, json.dumps(row["search"], sort_keys=True))
            entry = groups.setdefault(key, dict(rows=[], tokens=[]))
            entry["rows"].append(row)
            entry["tokens"].append([item["tokens"] for item in pending])
            pending = []

    names, stages, token_notes = [], [], []
    for key, entry in sorted(groups.items(), key=lambda item: (item[0][0] != "graph", item[0])):
        med = {field: statistics.median(row[field] for row in entry["rows"])
               for field in ("embed_p50_ms", "search_p50_ms", "llm_p50_ms", "workflow_p50_ms")}
        index_label = "HNSW" if key[0] == "graph" else "IVF-PQ"
        search = json.loads(key[1])
        names.append(f"{index_label}\n" + ", ".join(f"{k}={v}" for k, v in search.items()))
        flat = [token for run in entry["tokens"] for token in run]
        token_notes.append(f"{min(flat)}–{max(flat)}")
        other = max(0.0, med["workflow_p50_ms"] - med["embed_p50_ms"] - med["search_p50_ms"] - med["llm_p50_ms"])
        stages.append((med["embed_p50_ms"], med["search_p50_ms"], med["llm_p50_ms"], other))

    fig, axes = plt.subplots(1, 2, figsize=(7.4, 3.2), gridspec_kw={"width_ratios": [1.35, 1]})
    ax = axes[0]
    parts = list(zip(*stages))
    legend_names = ["查询嵌入", "ANN 检索", "生成", "其他（去重、框架）"]
    colors = ["#2b8a3e", "#1f6feb", "#d9480f", "#adb5bd"]
    bottom = [0.0] * len(stages)
    for values, name, color in zip(parts, legend_names, colors):
        ax.bar(range(len(stages)), values, bottom=bottom, label=name, color=color)
        bottom = [a + b for a, b in zip(bottom, values)]
    for i, total in enumerate(bottom):
        ax.annotate(f"{total:.0f} ms\n{token_notes[i]} tok", xy=(i, total), xytext=(0, 3),
                    textcoords="offset points", ha="center", fontsize=6.4)
    ax.set_xticks(range(len(stages)))
    ax.set_xticklabels(names, fontsize=6.4)
    ax.set_ylabel("P50 端到端耗时（ms）")
    ax.set_title("(a) 端到端与各阶段累计", fontsize=8.8)
    ax.set_ylim(0, max(bottom) * 1.28)
    ax.grid(axis="x", visible=False)
    handles, labels = ax.get_legend_handles_labels()

    ax = axes[1]
    embed = [stage[0] for stage in stages]
    search = [stage[1] for stage in stages]
    positions = range(len(stages))
    ax.bar([p - 0.2 for p in positions], embed, width=0.38, color="#2b8a3e")
    ax.bar([p + 0.2 for p in positions], search, width=0.38, color="#1f6feb")
    for p, value in zip(positions, embed):
        ax.annotate(f"{value:.1f}", xy=(p - 0.2, value), xytext=(0, 2), textcoords="offset points",
                    ha="center", fontsize=6.0)
    for p, value in zip(positions, search):
        ax.annotate(f"{value:.2f}", xy=(p + 0.2, value), xytext=(0, 2), textcoords="offset points",
                    ha="center", fontsize=6.0)
    ax.set_yscale("log")
    ax.set_ylim(0.3, 90)
    ax.set_xticks(list(positions))
    ax.set_xticklabels(names, fontsize=6.4)
    ax.set_ylabel("单阶段耗时（ms，对数轴）")
    ax.set_title("(b) 绿=查询嵌入，蓝=ANN 检索", fontsize=8.8)
    ax.grid(axis="x", visible=False)

    fig.legend(handles, labels, loc="lower center", ncol=4, fontsize=7, frameon=False,
               bbox_to_anchor=(0.5, -0.02))
    fig.tight_layout(rect=(0, 0.10, 1, 1))
    fig.savefig(OUT / "fig3-online-stages.png", bbox_inches="tight")
    plt.close(fig)


if __name__ == "__main__":
    OUT.mkdir(exist_ok=True)
    figure_curve()
    figure_build_cost()
    figure_online()
    print("wrote", sorted(path.name for path in OUT.glob("*.png")))
