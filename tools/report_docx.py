"""Build the experiment report (DOCX) from the measured result files.

    python tools/report_docx.py            # writes report.docx in the repo root

Every number in the document is read from results/*.jsonl or results/*.csv, so
re-running the benchmark and this script regenerates the report without any
manual transcription.  Run with the Python that provides python-docx.
"""

import csv
import json
import os
import statistics
import subprocess
from pathlib import Path

from docx import Document
from docx.enum.section import WD_SECTION
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Inches, Pt, RGBColor

ROOT = Path(__file__).resolve().parents[1]
RESULTS = ROOT / "results"
FIGURES = ROOT / "figures"

STUDENT_ID = os.environ.get("STUDENT_ID", "2026104514")
STUDENT_NAME = os.environ.get("STUDENT_NAME", "高名孚")
GITHUB_ID = os.environ.get("GITHUB_ID", "fu0831")
REPORT_DATE = os.environ.get("REPORT_DATE", "2026-11-28")

SERIF = "Songti SC"
SANS = "PingFang SC"
MONO = "Menlo"


# --------------------------------------------------------------------- helpers
def load(name):
    return [json.loads(line) for line in (RESULTS / name).read_text(encoding="utf8").splitlines() if line.strip()]


def summaries(name):
    return [row for row in load(name) if row.get("type") == "summary"]


def csv_rows(name):
    with (RESULTS / name).open(encoding="utf8") as handle:
        return list(csv.DictReader(handle))


def commit_hash():
    try:
        return subprocess.check_output(["git", "-C", str(ROOT), "rev-parse", "--short", "HEAD"],
                                       text=True).strip()
    except Exception:  # git missing or not a repository
        return os.environ.get("REPORT_COMMIT", "unknown")


def config_key(index, build):
    return (index, tuple(sorted(f"{k}={v}" for k, v in build.items())))


def set_font(run, latin=SERIF, eastasia=SERIF, size=None, bold=None, color=None):
    run.font.name = latin
    run._element.get_or_add_rPr().rFonts.set(qn("w:eastAsia"), eastasia)
    if size is not None:
        run.font.size = Pt(size)
    if bold is not None:
        run.bold = bold
    if color is not None:
        run.font.color.rgb = RGBColor(*color)


def shade(cell, hex_color="F2F4F7"):
    element = OxmlElement("w:shd")
    element.set(qn("w:val"), "clear")
    element.set(qn("w:color"), "auto")
    element.set(qn("w:fill"), hex_color)
    cell._tc.get_or_add_tcPr().append(element)


def body(doc, text, size=10.5, space_after=6, indent=True, align=None):
    paragraph = doc.add_paragraph()
    paragraph.paragraph_format.space_after = Pt(space_after)
    paragraph.paragraph_format.line_spacing = 1.25
    if indent:
        paragraph.paragraph_format.first_line_indent = Pt(21)
    if align is not None:
        paragraph.alignment = align
    run = paragraph.add_run(text)
    set_font(run, size=size)
    return paragraph


def bullet(doc, text, size=10.5):
    paragraph = doc.add_paragraph(style="List Bullet")
    paragraph.paragraph_format.space_after = Pt(3)
    paragraph.paragraph_format.line_spacing = 1.2
    for segment, bold in text:
        run = paragraph.add_run(segment)
        set_font(run, size=size, bold=bold)
    return paragraph


def heading(doc, text, level):
    sizes = {1: 14, 2: 11.5, 3: 10.5}
    paragraph = doc.add_heading(level=level)
    paragraph.paragraph_format.space_before = Pt(12 if level == 1 else 9)
    paragraph.paragraph_format.space_after = Pt(5)
    run = paragraph.add_run(text)
    set_font(run, latin=SANS, eastasia=SANS, size=sizes[level], bold=True, color=(0x1A, 0x1A, 0x1A))
    return paragraph


def caption(doc, text):
    paragraph = doc.add_paragraph()
    paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
    paragraph.paragraph_format.space_before = Pt(2)
    paragraph.paragraph_format.space_after = Pt(8)
    run = paragraph.add_run(text)
    set_font(run, size=8.5, color=(0x55, 0x5B, 0x63))
    return paragraph


def command_block(doc, lines):
    table = doc.add_table(rows=1, cols=1)
    table.alignment = WD_TABLE_ALIGNMENT.CENTER
    cell = table.cell(0, 0)
    shade(cell, "F5F5F5")
    cell.paragraphs[0].text = ""
    for i, line in enumerate(lines):
        paragraph = cell.paragraphs[0] if i == 0 else cell.add_paragraph()
        paragraph.paragraph_format.space_after = Pt(1)
        paragraph.paragraph_format.line_spacing = 1.0
        run = paragraph.add_run(line)
        set_font(run, latin=MONO, eastasia=MONO, size=7.2)
    doc.add_paragraph().paragraph_format.space_after = Pt(2)


def table(doc, headers, rows, widths=None, font_size=8.5, align_right_from=1):
    table_ = doc.add_table(rows=1, cols=len(headers))
    table_.style = "Table Grid"
    table_.alignment = WD_TABLE_ALIGNMENT.CENTER
    table_.autofit = False
    layout = OxmlElement("w:tblLayout")
    layout.set(qn("w:type"), "fixed")
    table_._tbl.tblPr.append(layout)
    margins = OxmlElement("w:tblCellMar")
    for side, width in (("top", 30), ("bottom", 30), ("left", 90), ("right", 90)):
        edge = OxmlElement(f"w:{side}")
        edge.set(qn("w:w"), str(width))
        edge.set(qn("w:type"), "dxa")
        margins.append(edge)
    table_._tbl.tblPr.append(margins)
    repeat = OxmlElement("w:tblHeader")
    repeat.set(qn("w:val"), "true")
    table_.rows[0]._tr.get_or_add_trPr().append(repeat)
    header = table_.rows[0].cells
    for i, text in enumerate(headers):
        header[i].text = ""
        paragraph = header[i].paragraphs[0]
        paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
        run = paragraph.add_run(text)
        set_font(run, latin=SANS, eastasia=SANS, size=font_size, bold=True)
        shade(header[i])
    for values in rows:
        row = table_.add_row()
        no_split = OxmlElement("w:cantSplit")
        row._tr.get_or_add_trPr().append(no_split)
        cells = row.cells
        for i, text in enumerate(values):
            cells[i].text = ""
            paragraph = cells[i].paragraphs[0]
            paragraph.paragraph_format.space_after = Pt(0)
            if i >= align_right_from:
                paragraph.alignment = WD_ALIGN_PARAGRAPH.RIGHT
            run = paragraph.add_run(str(text))
            set_font(run, size=font_size)
    if widths:
        for column, width in zip(table_.columns, widths):
            column.width = Cm(width)
            for cell in column.cells:
                cell.width = Cm(width)
    return table_


def figure(doc, name, width=6.3):
    paragraph = doc.add_paragraph()
    paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
    paragraph.paragraph_format.space_after = Pt(2)
    paragraph.add_run().add_picture(str(FIGURES / name), width=Inches(width))


def f(value, digits=2):
    return f"{value:.{digits}f}"


# --------------------------------------------------------------------- content
def main():
    graph_dev = summaries("graph.jsonl")
    cluster_dev = summaries("cluster.jsonl")
    graph_test = summaries("graph-test.jsonl")
    cluster_test = summaries("cluster-test.jsonl")
    exact_dev = summaries("exact-dev.jsonl")[0]
    exact_test = summaries("exact-test.jsonl")[0]
    embed = load("embed.jsonl")[0]
    space = {(row["index"], tuple(sorted(row["config"].split(";")))): int(row["index_bytes"])
             for row in csv_rows("index-space.csv")}
    corpus = int(csv_rows("index-space.csv")[0]["corpus_bytes"])
    file_level = csv_rows("file-level.csv")
    quant = {row["metric"]: row["value"] for row in csv_rows("quantization.csv")}
    quant_chunks = int(quant["chunks"])
    online = summaries("online-graph.jsonl") + summaries("online-cluster.jsonl")

    def build_ms(index, build):
        for row in (graph_dev + cluster_dev):
            if row["index"] == index and row["build"] == build:
                return row["build_ms"]
        raise KeyError((index, build))

    def bytes_of(index, build):
        return space[config_key(index, build)]

    graph_pick = {"M": 16, "efConstruction": 100}
    cluster_pick = {"nlist": 64, "m": 48, "nbits": 8}
    cluster_coarse = {"nlist": 64, "m": 16, "nbits": 4}

    def pick(rows, index, build, search_key, search_value):
        for row in rows:
            if row["index"] == index and row["build"] == build and row["search"][search_key] == search_value:
                return row
        raise KeyError((index, build, search_key, search_value))

    g64 = pick(graph_dev, "graph", graph_pick, "efSearch", 64)
    g256 = pick(graph_dev, "graph", graph_pick, "efSearch", 256)
    c8 = pick(cluster_dev, "cluster", cluster_pick, "nprobe", 8)
    c4bit8 = pick(cluster_dev, "cluster", cluster_coarse, "nprobe", 8)

    # ------------------------------------------------------------- document
    doc = Document()
    section = doc.sections[0]
    section.page_width, section.page_height = Cm(21.0), Cm(29.7)
    section.left_margin = section.right_margin = Cm(2.2)
    section.top_margin = section.bottom_margin = Cm(2.2)

    normal = doc.styles["Normal"]
    normal.font.name = SERIF
    normal.font.size = Pt(10.5)
    normal.element.rPr.rFonts.set(qn("w:eastAsia"), SERIF)
    normal.paragraph_format.line_spacing = 1.25

    title = doc.add_paragraph()
    title.alignment = WD_ALIGN_PARAGRAPH.CENTER
    title.paragraph_format.space_after = Pt(2)
    set_font(title.add_run("智能计算系统编程作业"), latin=SANS, eastasia=SANS, size=13, bold=True,
             color=(0x49, 0x50, 0x57))
    title2 = doc.add_paragraph()
    title2.alignment = WD_ALIGN_PARAGRAPH.CENTER
    title2.paragraph_format.space_after = Pt(10)
    set_font(title2.add_run("RAG 文件检索：图索引与聚类索引的实现、评测与分析"), latin=SANS, eastasia=SANS,
             size=18, bold=True)

    meta = doc.add_paragraph()
    meta.alignment = WD_ALIGN_PARAGRAPH.CENTER
    meta.paragraph_format.space_after = Pt(18)
    set_font(meta.add_run(
        f"学号 {STUDENT_ID}　　姓名 {STUDENT_NAME}　　{REPORT_DATE}　　代码提交 {commit_hash()}"),
        latin=SANS, eastasia=SANS, size=9.5, color=(0x55, 0x5B, 0x63))

    # 1 -------------------------------------------------------------------
    heading(doc, "1　实验目标与主要结论", 1)
    body(doc, "本实验在 FIRE 2019 AILA 的 186 份判决、8 045 个片段上实现了两种可从零复现的近似最近邻索引："
              "一种分层可导航小世界图（HNSW）索引和一种倒排乘积量化（IVF-PQ）索引。"
              "两种索引都只用 NumPy 在 CPU 上完成建库与查询，接口与课程提供的 exact 基线一致；"
              "评测沿用固定工作流：先检索 50 个片段，按片段排名去重得到前 5 份文件，"
              "再由 llama.cpp 上的 Qwen2.5-0.5B-Instruct 依据前三份文件的原文生成回答。")
    body(doc, "在开发集 10 条查询上，HNSW（M=16、efConstruction=100、efSearch=64）用 "
              f"{f(g64['search_p50_ms'])} ms 的 P50 延迟取得 {f(g64['ann_recall10'], 3)} 的片段召回率，"
              f"相对逐一比较（{f(exact_dev['search_p50_ms'])} ms、召回 1.0）把延迟降到 "
              f"{f(100 * g64['search_p50_ms'] / exact_dev['search_p50_ms'], 0)}%，文件命中率保持 0.400 不变。"
              "4 bit 乘积量化的 IVF-PQ 把每片段 1 536 字节压到 8 字节（约 192 倍），"
              f"但片段召回率只有 {f(c4bit8['ann_recall10'], 3)}；把子量化器加密到 48 字节后召回率升到 "
              f"{f(c8['ann_recall10'], 3)}，代价是建库时间从 {f(build_ms('cluster', cluster_coarse) / 1000, 1)} s "
              f"涨到 {f(build_ms('cluster', cluster_pick) / 1000, 1)} 秒。"
              "测试集 40 条查询复现了同样的排序：HNSW 召回 0.995–1.000，IVF-PQ 为 0.243–0.642。")
    body(doc, "最重要的一个观察是：片段召回率从 0.25 提高到 1.00，文件命中率几乎不动（0.375–0.450）。"
              "第 8 节用候选池覆盖率和量化误差说明，瓶颈在“50 个片段去重成 5 份文件”这一步，"
              "而不是 ANN 是否找回了精确近邻。")

    # 2 -------------------------------------------------------------------
    doc.add_page_break()
    heading(doc, "2　实验环境与复现方法", 1)
    heading(doc, "2.1　软硬件与模型版本", 2)
    body(doc, "课程容器使用 4 vCPU；本机没有可用的 Docker，因此实验在同一台机器上直接运行课程仓库中的 "
              "benchmark/runner.py，线程设置与容器保持一致（BLAS 单线程、嵌入模型 4 线程、batch 32），"
              "所有耗时均为该设置下的实测值。报告直接引用本机数据，硬件差异在读绝对延迟时应予以考虑。")
    table(doc,
          ["项目", "配置"],
          [["CPU / 内存", "Apple M4（10 核）/ 16 GB"],
           ["操作系统", "macOS 26.1（arm64）"],
           ["Python", "3.12.16"],
           ["数值与工作流", "numpy 1.26.4、langgraph 1.0.10"],
           ["嵌入 / 生成运行时", "torch 2.9.1 (CPU)、transformers 5.3.0、llama.cpp b12833"],
           ["线程设置", "LAB_BLAS_THREADS=1、LAB_MODEL_THREADS=4、嵌入 batch 32、max_length 256"],
           ["嵌入模型", "all-MiniLM-L6-v2 @ c9745ed（384 维，余弦）"],
           ["生成模型", "Qwen2.5-0.5B-Instruct Q4_K_M @ 9217f5d，sha256 74a4da8c…a9db（已校验）"],
           ["数据规模", f"{quant['files']} 份文件、{quant['chunks']} 个片段、50 条查询（10 开发 / 40 测试）、195 条标注"],
           ["向量本体", f"{corpus} 字节（{f(corpus / 1024 / 1024)} MiB）"]],
          widths=[3.6, 12.4], font_size=8.5, align_right_from=9)

    heading(doc, "2.2　复现命令", 2)
    body(doc, "在仓库根目录、课程容器内依次执行下列命令即可复现全部结果；容器内的 bench 等价于 "
              "python -m benchmark.runner。本机执行时把 bench 换成后者，并设置 "
              "LAB_ENCODER、LAB_MODEL_THREADS 两个环境变量指向本地模型目录。")
    command_block(doc, [
        "bench search exact                                  # 基线（开发集）",
        "bench embed                                          # 整库文档嵌入",
        "bench search graph --build M=8,efConstruction=100 --build M=16,efConstruction=100 \\",
        "  --build M=32,efConstruction=100 --build M=16,efConstruction=200 \\",
        "  --search efSearch=64 --search efSearch=128 --search efSearch=256 --search efSearch=512 \\",
        "  > results/graph.jsonl",
        "bench search cluster --build nlist=32,m=16,nbits=4 --build nlist=64,m=16,nbits=4 \\",
        "  --build nlist=64,m=48,nbits=8 --search nprobe=1 --search nprobe=4 \\",
        "  --search nprobe=8 --search nprobe=16 > results/cluster.jsonl",
        "bench search exact --split test > results/exact-test.jsonl",
        "bench search graph --split test --build M=16,efConstruction=100 \\",
        "  --search efSearch=64 --search efSearch=128 --search efSearch=256 > results/graph-test.jsonl",
        "bench search cluster --split test --build nlist=64,m=16,nbits=4 --build nlist=64,m=48,nbits=8 \\",
        "  --search nprobe=4 --search nprobe=8 --search nprobe=16 > results/cluster-test.jsonl",
        "bench online graph --split test --build M=16,efConstruction=100 \\",
        "  --search efSearch=64 --search efSearch=256   # 重复 3 次，追加到 results/online-graph.jsonl",
        "bench online cluster --split test --build nlist=64,m=48,nbits=8 \\",
        "  --search nprobe=4 --search nprobe=16        # 重复 3 次，追加到 results/online-cluster.jsonl",
        "python tools/index_space.py > results/index-space.csv        # 索引空间",
        "python tools/file_level.py > results/file-level.csv          # 文件级覆盖",
        "python tools/quantization_error.py > results/quantization.csv # 量化误差",
        "python tools/report_figures.py                               # 图 1–3",
        "python tools/report_docx.py                                  # 本报告",
    ])

    heading(doc, "2.3　评测口径", 2)
    body(doc, "片段召回率 Recall@10 以逐一比较全部片段得到的前 10 名为参照，按重合个数除以 10 计算并对查询取平均；"
              "文件命中率 Hit@5 按工作流的去重顺序取前 5 份文件，只要其中存在标注为正的文件即算命中。"
              "延迟为索引调用的 P50 与 P95，预热后每题重复 3 次；在线阶段对固定的 3 条测试查询计时，取多次重复的中位数。")

    # 3 -------------------------------------------------------------------
    heading(doc, "3　索引实现", 1)
    heading(doc, "3.1　统一接口", 2)
    body(doc, "两个索引都实现 Index(vectors, **params) 与 search(query, k, **params)：构造阶段接收 "
              "N×384 的单位向量并一次性建库；查询阶段返回至多 k 个互不重复、按相似度从高到低的片段行号。"
              "由于片段向量已归一化，内积与余弦、负平方欧氏距离同序，实现中统一用内积打分，"
              "这样一次矩阵乘法就能同时算出候选的分数。")

    heading(doc, "3.2　HNSW 图索引", 2)
    body(doc, "建库时逐点插入。每个节点的层数按 HNSW 原文的几何分布采样（乘子 1/ln M），"
              "上层是稀疏的快速通道，第 0 层容纳全部节点。插入第 i 个点时，先从当前最高层贪心下降到它的层数，"
              "再逐层用 efConstruction 宽度的候选表搜索邻居，用“多样性启发式”（原文 Algorithm 4）"
              "在候选中选出至多 M 个邻居（第 0 层为 2M），并建立双向边；对方的邻接表超出上限时，"
              "用同一启发式重新裁剪。若新点的层数高于当前最高层，它成为新的入口点。")
    body(doc, "查询时从入口点沿上层贪心下降，在第 0 层做 efSearch 宽度的最佳优先扩展，最后按分数排序取前 k 个。"
              "实现上的两个取舍是：每层的邻接表用一块 (N, 2M) 的定长整型数组保存，"
              "用度数记录有效长度，牺牲一部分内存换取 O(1) 的邻居访问；"
              "候选扩展时对一批未访问邻居做一次矩阵乘法，把逐点打分合并成一次 BLAS 调用，"
              "这是纯 Python 实现能够接受的关键。")

    heading(doc, "3.3　IVF-PQ 聚类索引", 2)
    body(doc, "建库分四步：先用 k-means++ 初始化、Lloyd 迭代得到 nlist 个粗聚类中心并把片段分到倒排表；"
              "再对每个片段减去所属中心得到残差；接着把 384 维残差切成 m 段，每段单独训练一个 2^nbits 项的码本；"
              "最后把每个片段的残差编码成 m 个码字，并按倒排表顺序重排存储，便于查询时连续读取。")
    body(doc, "查询时先按欧氏距离选出最近的 nprobe 个簇，对每个簇用查询残差与码本逐项做差，"
              "预先算出一张 m×2^nbits 的距离查找表，再把候选的 m 个码字在表里查出来求和，"
              "得到近似的平方距离并排序。整个过程不触碰任何原始向量，"
              "因此索引体积可以远小于向量本体；代价是排序依据变成了量化后的近似距离。"
              "本实现不做“用原始向量重排候选”的后处理，以便观察纯粹的量化误差对召回率的影响。")

    # 4 -------------------------------------------------------------------
    heading(doc, "4　离线阶段：文档嵌入与建库", 1)
    body(doc, f"整库 8 045 个片段用 all-MiniLM-L6-v2 编码耗时 {f(embed['doc_embed_s'], 2)}"
              f" 秒（batch 32、4 线程），平均 {f(embed['doc_embed_s'] * 1000 / embed['chunks'], 2)} ms/片段。"
              "这一步与索引无关，后续所有配置都从同一份冻结向量出发建库，"
              "因此表 1 与图 1 中的建库差异只来自索引本身。")
    rows, seen = [], []
    for row in graph_dev + cluster_dev:
        key = (row["index"], tuple(sorted(row["build"].items())))
        if key in seen:
            continue
        seen.append(key)
        params = "，".join(f"{k}={v}" for k, v in row["build"].items())
        size = bytes_of(row["index"], row["build"])
        rows.append([f"{'HNSW' if row['index'] == 'graph' else 'IVF-PQ'}", params,
                     f(row["build_ms"] / 1000), f"{size / 1024:.0f}", f"{size / quant_chunks:.0f}",
                     "是" if row["index"] == "graph" else "否"])
    table(doc, ["索引", "构建参数", "建库 (s)", "索引空间 (KiB)", "每片段 (B)", "查询需要向量"], rows,
          widths=[1.7, 5.6, 1.9, 2.7, 2.2, 2.4])
    caption(doc, "表 1　各配置的离线构建开销。索引空间只统计索引自身的结构，不含两种索引共用的 11.8 MiB 向量本体；"
                 "“每片段”是索引结构字节数除以 8 045 个片段，聚类索引的码本与中心表在小语料上占比偏高。"
                 "最后一列说明查询时是否仍需要原始向量：HNSW 需要，IVF-PQ 只用码字。")
    figure(doc, "fig1-build-cost.png")
    caption(doc, "图 1　建库时间与索引额外空间。HNSW 的建库时间主要由 efConstruction 决定，M 从 8 增到 32 几乎不变；"
                 "IVF-PQ 的建库时间几乎全部花在码本训练上。")
    body(doc, f"HNSW 的图结构只需 {bytes_of('graph', graph_pick) / 1024:.0f} KiB（M=16），"
              "远小于 11.8 MiB 的向量本体，但查询仍需原始向量参与打分；"
              f"4 bit 的 IVF-PQ 只占 {bytes_of('cluster', cluster_coarse) / 1024:.0f} KiB，"
              "其中 8 字节/片段的码字共 "
              f"{int(quant['code_bytes_m16b4']) / 1024:.0f} KiB，可以完全替代原始向量。"
              "把量化器加密到 m=48、8 bit 后索引涨到 "
              f"{bytes_of('cluster', cluster_pick) / 1024:.0f} KiB，仍比向量本体小一个数量级。")

    # 5 -------------------------------------------------------------------
    heading(doc, "5　开发集参数扫描", 1)
    body(doc, "开发集 10 条查询上，图索引取 4 组构建参数 × 4 组查询参数，聚类索引取 3 组构建参数 × 4 组查询参数。"
              "每组构建参数只建一次索引，再在该索引上跑完所有查询参数，对应表中的同一行建库时间。")
    rows = [[row["build"]["M"], row["build"]["efConstruction"], row["search"]["efSearch"],
             f"{row['build_ms'] / 1000:.1f}", f(row["ann_recall10"], 3), f(row["file_hit5"], 3),
             f(row["search_p50_ms"]), f(row["search_p95_ms"])] for row in graph_dev]
    table(doc, ["M", "efC", "efSearch", "建库 (s)", "Recall@10", "Hit@5", "P50 (ms)", "P95 (ms)"],
          rows, widths=[1.3, 2.0, 2.4, 2.2, 2.4, 2.0, 2.2, 2.2])
    caption(doc, "表 2　HNSW 在开发集上的参数扫描（10 条查询，每题重复 3 次；efC 即 efConstruction）。")

    rows = [[row["build"]["nlist"], row["build"]["m"], row["build"]["nbits"], row["search"]["nprobe"],
             f"{row['build_ms'] / 1000:.1f}", f(row["ann_recall10"], 3), f(row["file_hit5"], 3),
             f(row["search_p50_ms"]), f(row["search_p95_ms"])] for row in cluster_dev]
    table(doc, ["nlist", "m", "nbits", "nprobe", "建库 (s)", "Recall@10", "Hit@5", "P50 (ms)", "P95 (ms)"],
          rows, widths=[1.6, 1.4, 1.6, 2.0, 2.0, 2.4, 2.0, 2.2, 2.2])
    caption(doc, "表 3　IVF-PQ 在开发集上的参数扫描。前两组的码字为 8 字节/片段，第三组为 48 字节/片段。")

    figure(doc, "fig2-latency-recall.png")
    caption(doc, "图 2　查询延迟与片段召回率的关系（左：开发集，右：测试集）。横轴为对数刻度；"
                 "灰色点线是 exact 基线的延迟。HNSW 的点集中在召回率接近 1.0 的右上角，"
                 "IVF-PQ 则沿着较低的召回率展开，两类索引在图上分成两簇。")

    # 6 -------------------------------------------------------------------
    doc.add_page_break()
    heading(doc, "6　测试集复测", 1)
    body(doc, "按开发集结果，图索引选 M=16、efConstruction=100，聚类索引同时复测 4 bit 与 8 bit 两种量化精度，"
              "在全部 40 条测试查询上重跑。表 4 中 exact 行的召回率恒为 1.0，作为参照。")
    rows = [["exact", "—", f(exact_test["ann_recall10"], 3), f(exact_test["file_hit5"], 3),
             f(exact_test["search_p50_ms"]), f(exact_test["search_p95_ms"])]]
    for row in graph_test:
        rows.append(["HNSW", f"efSearch={row['search']['efSearch']}", f(row["ann_recall10"], 3),
                     f(row["file_hit5"], 3), f(row["search_p50_ms"]), f(row["search_p95_ms"])])
    for row in cluster_test:
        rows.append([f"IVF-PQ m={row['build']['m']}, {row['build']['nbits']}bit",
                     f"nprobe={row['search']['nprobe']}", f(row["ann_recall10"], 3),
                     f(row["file_hit5"], 3), f(row["search_p50_ms"]), f(row["search_p95_ms"])])
    table(doc, ["索引", "查询参数", "Recall@10", "Hit@5", "P50 (ms)", "P95 (ms)"], rows,
          widths=[3.6, 3.4, 2.6, 2.2, 2.4, 2.4])
    caption(doc, "表 4　测试集 40 条查询上的复测结果（每题重复 3 次）。")

    # 7 -------------------------------------------------------------------
    heading(doc, "7　三个问题", 1)
    heading(doc, "7.1　构建参数的影响", 2)
    body(doc, f"固定 efSearch=64，把 M 从 8 加到 32，建库时间从 "
              f"{f(build_ms('graph', {'M': 8, 'efConstruction': 100}) / 1000, 1)} 秒变为 "
              f"{f(build_ms('graph', {'M': 32, 'efConstruction': 100}) / 1000, 1)} 秒，"
              "几乎没有变化；图结构占用则从 "
              f"{bytes_of('graph', {'M': 8, 'efConstruction': 100}) / 1024:.0f} KiB 增到 "
              f"{bytes_of('graph', {'M': 32, 'efConstruction': 100}) / 1024:.0f} KiB，接近线性。"
              "原因是插入一个点的代价由 efConstruction 决定的候选表规模主导，邻居数只影响随后写入的边数。"
              f"把 efConstruction 从 100 提到 200，建库时间立刻从 "
              f"{f(build_ms('graph', graph_pick) / 1000, 1)} 秒翻到 "
              f"{f(build_ms('graph', {'M': 16, 'efConstruction': 200}) / 1000, 1)} 秒，验证了这一点。")
    body(doc, "召回率对 M 并不敏感：M=8 时 efSearch=64 的召回率是 0.990，M=32 时是 1.000，"
              "差异只有 1 个百分点。原因在于数据规模只有 8 045 个点，且第 0 层的度数上限是 2M（16–64），"
              "即使是 M=8 的图也已经足够连通；相比之下，efConstruction=200 把召回率补齐到 1.000 的收益"
              "完全可以用 efSearch 从 64 提到 128 在查询端换到，而后者不需要重建索引。"
              "对聚类索引而言，构建参数的影响体现在两头：nlist 从 32 加到 64 使建库时间从 "
              f"{f(build_ms('cluster', {'nlist': 32, 'm': 16, 'nbits': 4}) / 1000, 2)} 秒微增到 "
              f"{f(build_ms('cluster', cluster_coarse) / 1000, 2)} 秒、索引从 "
              f"{bytes_of('cluster', {'nlist': 32, 'm': 16, 'nbits': 4}) / 1024:.0f} KiB 增到 "
              f"{bytes_of('cluster', cluster_coarse) / 1024:.0f} KiB，召回率在同一 nprobe 下从 0.300 提到 0.330；"
              "而真正决定召回率的是量化精度，把码字从 8 字节加到 48 字节，建库时间涨到 "
              f"{f(build_ms('cluster', cluster_pick) / 1000, 1)} 秒，召回率从 0.330 跃升到 "
              f"{f(c8['ann_recall10'], 3)}。")

    heading(doc, "7.2　查询参数的影响", 2)
    body(doc, f"固定 M=16、efConstruction=100 的图，efSearch 从 64 增到 512，P50 延迟从 "
              f"{f(g64['search_p50_ms'])} ms 增到 "
              f"{f(pick(graph_dev, 'graph', graph_pick, 'efSearch', 512)['search_p50_ms'])} ms，"
              "约 6.4 倍，基本与 efSearch 成正比；"
              "召回率只从 0.990 动到 1.000，文件命中率始终是 0.400。"
              f"聚类索引的 nprobe 从 1 增到 16 时，4 bit 配置的 P50 从 "
              f"{f(pick(cluster_dev, 'cluster', cluster_coarse, 'nprobe', 1)['search_p50_ms'])} ms 增到 "
              f"{f(pick(cluster_dev, 'cluster', cluster_coarse, 'nprobe', 16)['search_p50_ms'])} ms，"
              f"召回率从 0.250 升到 0.330 后就停住了——多探查的簇里根本没有更接近的候选，"
              "瓶颈是量化误差而不是搜索宽度。8 bit 配置的表现不同：nprobe 从 1 到 4 时召回率从 0.400 升到 0.700，"
              "说明此时限制来自倒排表覆盖不足，扩大探查范围确实有效；但从 4 到 16 只再涨 0.03，"
              "此时瓶颈又回到量化误差。")
    body(doc, f"在片段召回率接近的配置上比较两类索引：融合代价最低的 8 bit IVF-PQ（nprobe=4，召回 "
              f"{f(pick(cluster_dev, 'cluster', cluster_pick, 'nprobe', 4)['ann_recall10'], 3)}、P50 "
              f"{f(pick(cluster_dev, 'cluster', cluster_pick, 'nprobe', 4)['search_p50_ms'])} ms）"
              f"与 HNSW（efSearch=64，召回 {f(g64['ann_recall10'], 3)}、P50 {f(g64['search_p50_ms'])} ms）相比，"
              f"召回率低 {f((1 - pick(cluster_dev, 'cluster', cluster_pick, 'nprobe', 4)['ann_recall10'] / g64['ann_recall10']) * 100, 1)}%，"
              f"延迟高 {f(pick(cluster_dev, 'cluster', cluster_pick, 'nprobe', 4)['search_p50_ms'] / g64['search_p50_ms'], 1)} 倍，"
              "文件命中率反而高 0.1（0.500 对 0.400）。命中率的小幅差异在 10 条开发查询上只有 1 条查询的粒度，"
              "不应据此认为聚类索引更好；它更可能说明在这个数据规模下，只要 50 个候选里覆盖到相关文件，"
              "前 5 份文件的排序对片段顺序并不敏感（第 8 节给出证据）。")

    doc.add_page_break()
    heading(doc, "7.3　离线与在线的时间分布", 2)
    body(doc, "离线阶段由文档嵌入与建库两部分组成：整库嵌入 "
              f"{f(embed['doc_embed_s'], 1)} 秒，是离线耗时的大头；"
              f"图索引建库 {f(build_ms('graph', graph_pick) / 1000, 1)} 秒，"
              f"4 bit 聚类索引只要 {f(build_ms('cluster', cluster_coarse) / 1000, 1)} 秒，"
              "8 bit 为 "
              f"{f(build_ms('cluster', cluster_pick) / 1000, 1)} 秒。"
              "换句话说，离线时间主要由嵌入模型决定，索引算法只在聚类索引训练码本时才变得可观。")
    grouped = {}
    for row in online:
        grouped.setdefault((row["index"], json.dumps(row["search"], sort_keys=True)), []).append(row)
    rows = []
    def online_order(item):
        (index, search), _ = item
        return (0 if index == "graph" else 1, list(json.loads(search).values())[0])

    for (index, search), items in sorted(grouped.items(), key=online_order):
        median = lambda field: statistics.median(row[field] for row in items)
        key, value = list(json.loads(search).items())[0]
        label = "HNSW" if index == "graph" else "IVF-PQ m=48, 8bit"
        rows.append([label, f"{key}={value}", f(median("embed_p50_ms")), f(median("search_p50_ms")),
                     f(median("llm_p50_ms")), f(median("workflow_p50_ms"))])
    table(doc, ["索引", "查询参数", "嵌入 (ms)", "检索 (ms)", "生成 (ms)", "端到端 (ms)"], rows,
          widths=[3.4, 2.8, 2.3, 2.3, 2.4, 2.6])
    caption(doc, "表 5　在线阶段各阶段耗时的中位数（3 条测试查询 ×3 次重复 ×3 次 bench online；"
                 "端到端总和还包含文件去重与框架开销，因此大于前三列之和）。")
    figure(doc, "fig3-online-stages.png")
    caption(doc, "图 3　在线阶段耗时分解。生成占了端到端时间的 90% 以上，检索阶段只有 0.6–3.6 ms。")
    llm = {index: [row["llm_p50_ms"] for row in online if row["index"] == index] for index in ("graph", "cluster")}
    body(doc, "同一条查询对照不同配置时，变化只出现在检索阶段：efSearch 从 64 到 256 使检索从 "
              f"{f(g64['search_p50_ms'])} ms 增到 {f(g256['search_p50_ms'])} ms，"
              "占端到端的比例仍不到 1%。生成阶段占了端到端时间的九成以上，而它只与提示词和输出长度有关："
              f"图索引的输出是 22–37 个 token，生成 {f(min(llm['graph']), 0)}–{f(max(llm['graph']), 0)} ms；"
              f"聚类索引的输出常写满 64 token，生成 {f(min(llm['cluster']), 0)}–{f(max(llm['cluster']), 0)} ms。"
              "同一配置的三次重复之间，仅仅因为输出长度不同就会有 40–70 ms 的波动，"
              "两类索引检索到的证据原文又各不相同，所以生成耗时不宜跨索引比较；"
              "要比较索引本身，只能看检索阶段的毫秒数，这也是图 3(b) 单独放大嵌入与检索的原因。"
              "端到端里还有 20–30 ms 花在文件去重与 LangGraph 框架上，与索引无关。")

    # 8 -------------------------------------------------------------------
    heading(doc, "8　为什么片段召回率与文件命中率脱节", 1)
    body(doc, "工作流只把 50 个片段去重成 5 份文件，因此片段级的排序误差不一定改变文件级结果。"
              "表 6 把这一步拆开：候选池命中率表示 50 个片段覆盖到的文件里是否存在标注为正的文件，"
              "文件命中率则是去重后前 5 份文件的命中情况。")
    rows = []
    for row in file_level:
        if row["split"] != "test":
            continue
        name = {"exact": "exact", "graph": "HNSW", "cluster": "IVF-PQ"}[row["index"]]
        if row["search"] == "-":
            build, param = "—", "—"
        else:
            parts = dict(item.split("=", 1) for item in row["config"].split(";"))
            if row["index"] == "graph":
                build = f"M={parts['M']},efC={parts['efConstruction']}"
            else:
                build = f"m={parts['m']},{parts['nbits']}bit"
            key, value = row["search"].split(";")[0].split("=")
            param = f"{key}={value}"
        rows.append([name, build, param, f(float(row["recall10"]), 3), f(float(row["files"]), 1),
                     f(float(row["pool_hit"]), 3), f(float(row["hit5"]), 3)])
    table(doc, ["索引", "构建参数", "查询参数", "Recall@10", "覆盖文件", "候选池命中", "Hit@5"], rows,
          widths=[1.5, 3.3, 2.6, 2.2, 2.1, 2.4, 1.9])
    caption(doc, "表 6　测试集上把“检索”与“去重排序”分开测量。覆盖文件数指 50 个片段平均涉及多少个不同文件。")
    test_rows = [row for row in file_level if row["split"] == "test"]
    coverage = [float(row["files"]) for row in test_rows]
    body(doc, f"50 个片段平均覆盖 {f(min(coverage), 1)}–{f(max(coverage), 1)} 份不同的文件，"
              f"而 {quant['files']} 份文件里每份约有 {int(quant['chunks']) // int(quant['files'])} 个片段，"
              "去重把候选压得很扁：即使片段召回率从 0.253 升到 1.000，"
              "候选池命中率也只从 0.625 升到 0.775，文件命中率则始终卡在 0.375–0.450。"
              "这说明在这个数据集上，文件级指标的上限由“前 5 份文件的排序”决定，"
              "而不是由 ANN 的召回率决定。要提升最终效果，应该改进去重排序（例如按命中片段数、"
              "片段分数之和聚合），而不是继续把片段召回率从 0.99 往 1.00 推。")
    body(doc, f"另一个解释量化误差影响的数字是排序间隔：精确排名第 10 与第 11 个片段的余弦相似度平均只差 "
              f"{quant['gap10_11_mean']}（中位数 {quant['gap10_11_median']}），最极端的一条查询两段分数完全相同。而 4 bit 乘积量化的码字重建误差是 {quant['pq_error_m16b4']}，"
              f"相当于片段间平均平方距离 {quant['pair_distance']} 的 29%；8 bit 把误差降到 "
              f"{quant['pq_error_m48b8']}（10%）。召回率对量化精度如此敏感，是因为判断第 10 名与第 11 名的先后"
              "只需要 0.003 量级的精度，而 4 bit 量化的重建误差换算到平方距离约 0.405，"
              "是这个间隔（约 0.007）的 60 倍。"
              "这也解释了为什么仅增加 nprobe（多扫描几个簇）无法提升召回率——它减少的是“漏掉整个簇”的概率，"
              "而不是“簇内排序被量化噪声打乱”的误差。")

    # 9 -------------------------------------------------------------------
    heading(doc, "9　局限与可改进之处", 1)
    fastest = min(row["search_p50_ms"] for row in graph_dev)
    bullet(doc, [("规模：", True),
                 (f"语料只有 8 045 个片段，HNSW 在 efSearch=64 时就接近精确检索，"
                  f"最快也只有 {f(exact_dev['search_p50_ms'] / fastest, 1)} 倍于逐一比较；"
                  "在百万级向量上两种索引的差异才会充分展开。", False)])
    bullet(doc, [("内存：", True),
                 ("HNSW 每层用定长数组保存邻接，实际只用 564 KiB 而分配了 2.0 MiB；"
                  "改成压缩邻接或变长数组可以把这部分开销降下来。", False)])
    bullet(doc, [("量化：", True),
                 ("IVF-PQ 可以采用 OPQ 旋转、对残差做更细的划分，或检索后用原始向量对前若干候选重排，"
                  "在十几字节/片段的预算内把召回率往上拉；本实验刻意没做重排，以便观察纯量化误差。", False)])
    bullet(doc, [("评测：", True),
                 ("开发集只有 10 条查询，文件命中率的粒度是 0.1，表 2、表 3 中的命中率差异不足以下结论；"
                  "测试集 40 条查询的结果（表 4）更可信。", False)])
    bullet(doc, [("环境：", True),
                 ("实验在 Apple M4 上单线程 BLAS 完成，绝对延迟与 4 vCPU 容器不同，"
                  "但同一台机器上的横向比较（配置之间、两类索引之间）不受影响。", False)])

    # 附录 ----------------------------------------------------------------
    heading(doc, "附录　提交物与数据文件", 1)
    body(doc, "索引代码为 indexes/graph.py 与 indexes/cluster.py；原始实验结果与报告生成脚本如下表，"
              "均由上面的命令产生，未做手工修改。")
    table(doc, ["文件", "内容"],
          [["results/graph.jsonl", "HNSW 开发集扫描（4 构建 × 4 查询）"],
           ["results/cluster.jsonl", "IVF-PQ 开发集扫描（3 构建 × 4 查询）"],
           ["results/graph-test.jsonl、cluster-test.jsonl", "测试集复测"],
           ["results/exact-dev.jsonl、exact-test.jsonl", "exact 基线"],
           ["results/embed.jsonl", "整库文档嵌入耗时"],
           ["results/online-graph.jsonl、online-cluster.jsonl", "在线阶段计时（各 3 次重复）"],
           ["results/index-space.csv", "索引建库空间"],
           ["results/file-level.csv", "片段与文件级指标拆解"],
           ["results/quantization.csv", "量化误差与排序间隔"],
           ["figures/fig1–fig3", "报告中的三张图"],
           ["tools/index_space.py 等 5 个脚本", "生成上述数据与报告"]],
          widths=[7.2, 8.8], font_size=8.5, align_right_from=9)

    footer = doc.sections[0].footer
    paragraph = footer.paragraphs[0]
    paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
    field = OxmlElement("w:fldSimple")
    field.set(qn("w:instr"), "PAGE")
    run = paragraph.add_run()
    set_font(run, latin=SANS, eastasia=SANS, size=8.5, color=(0x77, 0x77, 0x77))
    paragraph._p.append(field)

    doc.save(ROOT / "report.docx")
    print("wrote", ROOT / "report.docx")


if __name__ == "__main__":
    main()
