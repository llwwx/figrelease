<div align="center">

<img src="assets/banner.zh-CN.svg" width="100%" alt="figrelease · 在最终版面上，重新量一遍。">

[English](README.md) · **简体中文** · [CI](https://github.com/llwwx/figrelease/actions/workflows/ci.yml) · [许可](LICENSE)

**按 LaTeX 版面上的实际印刷尺寸检查插图，发现缺失或过期的导出图与虚高的 DPI 标注。**

</div>

**1 分钟上手 · 把投稿前检查变成修订清单。** 在项目根目录用 Python 3.10+ 按 LaTeX 实际排版宽度检查内置图件。Fig2 宽 900 像素，文件头标称 800 DPI，但排成 7.16 英寸时实际只有 125.7 DPI。

```bash
python -m pip install .
figrelease audit examples/broken/figures --tex examples/broken/manuscript.tex --checklist review.md
```

```text
6 figure(s), 17 file(s): 10 FAIL, 6 WARN -> FAIL
```

该示例返回 `1`。打开 `review.md`，可逐项勾选问题，包括未编号文件和 LaTeX 引用缺失。启用 `--strict` 后，警告也进入阻塞组。清单仅汇总审计结果，不改动图件，也不保证满足期刊的全部要求。

在项目根目录运行 `python -m http.server 8000 --bind 127.0.0.1 --directory space`，访问 `http://127.0.0.1:8000/` 打开[浏览器演示](space/index.html)。实时检查给出 **10 FAIL, 5 WARN**。Python 另检出 Fig1 的整幅画布布局漂移。点击 **Download checklist** 可以保存浏览器检出的 15 项问题。

[下载演示视频 · 34.2 秒 · 1080p · 3.6 MB](https://github.com/llwwx/figrelease/releases/download/showcase-20261230/figrelease-demo.mp4) · [双语字幕](https://github.com/llwwx/figrelease/releases/download/showcase-20261230/figrelease-demo.vtt) · [实测导出 `figure-review.md`](https://github.com/llwwx/figrelease/releases/download/showcase-20261230/figure-review.md) · [发布页](https://github.com/llwwx/figrelease/releases/tag/showcase-20261230)

<a href="https://github.com/llwwx/figrelease/releases/tag/showcase-20261230"><img src="assets/preview.webp" alt="图件排版后的分辨率真有 800 DPI 吗？" width="100%"></a>

解压仓库后，双击 [assets/watch.html](assets/watch.html) 可按章节播放，也可选取已下载的 MP4 离线观看。

<div align="center">

[为什么需要 figrelease？](#为什么需要-figrelease) · [快速上手](#快速上手) · [解读结果](#解读结果) · [输入、输出与退出码](#输入输出与退出码) · [发布前验证](#发布前验证)

</div>

## 为什么需要 figrelease？


在论文修回与终稿（camera-ready）提交阶段，图表包经常出现 LaTeX 编译和常规 DPI 检查脚本都发现不了的隐蔽故障：

- **跨格式版本漂移**：修改了 `Fig1.py` 或 `Fig4.drawio` 后只重新导出了 PNG，漏掉了 EPS/PDF，导致手稿 PDF 与期刊排版包暗中提交了**两个不同版本的图**。
- **虚假 DPI 文件头**：PNG `pHYs` 或 TIFF 标签写着 `800 dpi`，但实际像素只有 `900 px`，放进 `7.16 in` 的 `\textwidth` 跨栏图后，真实印刷分辨率仅有 **`125.7 dpi`**。
- **伪矢量包装**：把低清位图套壳塞进 `.eps` 或 `.pdf`，单靠扩展名检查完全漏网。
- **文件系统 `mtime` 不可靠**：`git checkout`、解压压缩包、Overleaf 同步或 `optipng` 压缩都会改写 `mtime`，纯 `mtime` 策略在基准测试中会导致 **50% 干净图表包误报**，且在检出后失效。
- **手稿闭环与命名失配**：`\includegraphics` 缺图、强行指定非等比 `width=`+`height=` 拉伸变形、缺少可编辑源文件、编号冲突（`Fig5.png` 与 `fig_05.png`）、孤儿图与含空格文件名。

`figrelease` 仅使用 **Python 标准库**（无需 Pillow、Ghostscript、Poppler 或 NumPy），一站式审计整个图表目录与 `.tex` 手稿。

---

<p align="center">
  <img src="assets/concept.zh-CN.svg" width="960" alt="同样的排版宽度，揭示低分辨率导出">
</p>

## 快速上手

需要 Python 3.10+ 和 Git。运行时无需安装 Pillow 或其他影像处理依赖。

```bash
# 从源码安装
git clone https://github.com/llwwx/figrelease.git
cd figrelease
python -m pip install .

# 审计健康示例（严格模式，任何 WARN 视为失败）
figrelease audit examples/healthy/figures --tex examples/healthy/manuscript.tex --strict
```

实际健康示例输出：

```text
4 figure(s), 13 file(s): 0 FAIL, 0 WARN -> PASS
```

下面的缺陷示例预期退出码为 **1**，并生成 SVG 看板及带 SHA-256 的清单：

```bash
# 审计缺陷示例，并输出 SVG 验收看板与带 SHA-256 的投稿清单
figrelease audit examples/broken/figures --tex examples/broken/manuscript.tex \
  --svg dashboard.svg --manifest MANIFEST.md

# 输出 JSON（适合接入 CI 门禁）
figrelease audit figures/ --tex manuscript.tex --json

# 查看内置期刊版宽预设（IEEE、Elsevier、Springer Nature、Nature、ACM、APS）
figrelease presets

# 查看单个文件的完整解析信息
figrelease inspect examples/broken/figures/Fig4.drawio
```

退出码约定：`0` = 通过，`1` = 存在 `FAIL`（或 `--strict` 下存在 `WARN`），`2` = 参数或输入路径错误。空目录与无法映射图号的图件包明确判定失败，不会出现空数据通过。

### CLI 输出节选（`examples/broken`）

```text
figrelease 1.0.0  preset=ieee  column=3.50in  text=7.16in  tex=manuscript.tex
Figure  Src  Vec  Ras  Width   Eff.DPI  Drift                 Status
------  ---  ---  ---  ------  -------  --------------------  ------
fig1    +    +    +    3.50in  788.6    aspect,colour,layout  FAIL
fig2    +    +    +    7.16in  125.7    -                     FAIL
fig3    +    +    +    3.50in  68.6     -                     FAIL
fig4    +    +    +    3.50in  600.0    text,time             FAIL
fig5    -    +    +    3.50in  600.0    -                     FAIL
fig7    -    +    +    3.50in  600.0    -                     WARN

6 figure(s), 17 file(s): 10 FAIL, 6 WARN -> FAIL
```

健康示例看板（`examples/healthy`，`--strict` 下 `0 FAIL, 0 WARN -> PASS`）：

<img src="docs/figures/dashboard_healthy.svg" alt="figrelease 对 examples/healthy 生成的 SVG 验收看板" width="100%"/>

---

<p align="center">
  <img src="assets/demo.zh-CN.svg" width="960" alt="examples/broken · manuscript.tex">
</p>

图中命令在 `examples/broken/` 下运行。其他问题见[完整审计图](docs/figures/dashboard_broken.svg)。

## 解读结果

用导出像素数除以手稿指定的印刷宽度。只修改 DPI 标签不会改变这个值。请按需要的尺寸重新导出，再次审计。

```python
from figrelease.audit import audit

report = audit(["examples/broken/figures"], tex="examples/broken/manuscript.tex")
bad = [f for f in report["findings"] if f["code"] == "low-dpi"]
fig2 = next(f for f in bad if f["unit"] == "fig2")
assert fig2["data"]["eff"] == 125.7
```

安装后可将这条命令加入 CI，检查示例是否通过。

```bash
figrelease audit examples/healthy/figures --tex examples/healthy/manuscript.tex --strict
```

## 输入、输出与退出码

| 项目 | 约束 |
| --- | --- |
| `audit PATH...` | 文件或目录，可用 `--tex` 指定手稿。 |
| `--width` / `--kind` | 宽度须为正的物理长度。图件类别可写成 `fig2=line`、`fig2=mixed` 或 `fig2=photo`。 |
| `--svg` / `--manifest` / `--checklist` | 审计图、提交清单和 Markdown 修订清单各用不同的输出路径。会覆盖已有报告，保护输入文件。 |

`0` 通过 · `1` 有失败项，或在严格模式下出现警告 · `2` 参数或文件错误。

`fig2` 问题记录的部分 `data` 字段

```json
{"eff":125.7,"threshold":600,"width_in":7.16}
```

## 核心架构（M1–M3）

内置纯 Python 解析器，直接读取 **PNG、TIFF（无压缩/LZW/Deflate/PackBits）、JPEG、EPS/PS、PDF/AI、SVG/SVGZ、draw.io（明文与压缩）、Python/Jupyter/MATLAB/R 绘图脚本及 LaTeX 源码**：

- **M1 闭环与打包规范**：图号归一化（`Fig1` / `fig_01` / `plot_fig01.py`）、三槽位检查（源文件 / 矢量 / 位图）、`\documentclass` 期刊预设自动识别、`\graphicspath` 与 `figure*`/`subfigure`/`minipage` 真实印刷宽度解析、非等比拉伸检测。
- **M2 分辨率与矢量完整性**：真实有效 DPI = `像素宽 / TeX 印刷宽度(英寸)`（免疫伪造文件头）、自动识别 `line` (600 dpi) / `mixed` (500 dpi) / `photo` (300 dpi) 阈值、结构化检测 EPS/PDF/SVG 内单张包装位图（`pseudo-vector`）及未嵌入字体。
- **M3 五维跨格式版本漂移检测**：
  1. `drift-aspect`：跨格式画幅纵横比校验；
  2. `drift-layout`：48×48 **全墨 + 深色结构**双层占空网格（完整支持 PDF `W`、EPS `rectclip`/`clip`、SVG `clipPath` 裁剪框），可检出重排、图例移位、加框、间距与字号变化；
  3. `drift-text`：连字归一化（NFKC + PDF `/ToUnicode` & `/Differences` + EPS 同基线词拼接）的跨导出及源码文本比对；
  4. `drift-colour`：全局色相 + 8×8 空间色相分布 + 嵌入式图像 4×4 严格内点分块 RGB 误差，可检出子图互换（`ai/swap`、`rs/swap`）、换色表（`rs/cmap`）与局部改色；
  5. `drift-time`：仅比对文件内嵌元数据时间戳（`CreationDate` / `dc:date` / `modified`），彻底免疫 `git checkout` 与文件同步误报。

---

## 960 组基准测试与消融实验

以下为归档基准的测量结果。在覆盖 4 类制图生态（`mpl`、`drawio`、`ai`、`rs`）、18 种内容变异及 3 类导出时间线（同会话、`git checkout`、文件同步/压缩触碰）的 **960 个 bundle（3 组随机种子）** 上完成全量消融（阈值仅在 `seed0` 上标定，`seed1, seed2` 严格留出验证）：

<img src="docs/figures/Fig1_ablation.png" alt="960-bundle 消融结果与 18 类变异的五维信号归因热图" width="100%"/>

| 配置 | 漂移召回 (R) | 漂移误报 (FPR) | 漂移 F1 | 伪矢量 R | 低清 R | 低清 FPR | 槽位 FPR | 干净通过率 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| **Full model（完整模型）** | **0.898 ± 0.006** | **0.000 ± 0.000** | **0.946 ± 0.004** | **1.000** | **1.000** | **0.000** | **0.000** | **1.000 ± 0.000** |
| *留出验证集 (`seed1, seed2`)* | *0.902 ± 0.004* | *0.000 ± 0.000* | *0.949 ± 0.002* | *1.000* | *1.000* | *0.000* | *0.000* | *1.000 ± 0.000* |
| M1 → 精确文件名、无 TeX 宽度 | 0.849 ± 0.004 | 0.000 ± 0.000 | 0.918 ± 0.002 | 1.000 | 0.969 | 0.941 | 0.396 | 0.000 ± 0.000 |
| M2 → 文件头 DPI、仅看后缀 | 0.898 ± 0.006 | 0.000 ± 0.000 | 0.946 ± 0.004 | 0.000 | 0.479 | 0.459 | 0.000 | 0.521 ± 0.039 |
| M3 → 仅比对 `mtime` | 0.695 ± 0.028 | 0.167 ± 0.000 | 0.715 ± 0.018 | 1.000 | 1.000 | 0.000 | 0.000 | 0.500 ± 0.000 |
| M3 → 仅看文件是否存在 | 0.000 ± 0.000 | 0.000 ± 0.000 | 0.000 ± 0.000 | 1.000 | 1.000 | 0.000 | 0.000 | 1.000 ± 0.000 |
| M3 布局 → 仅全墨网格 | 0.854 ± 0.004 | 0.000 ± 0.000 | 0.921 ± 0.002 | 1.000 | 1.000 | 0.000 | 0.000 | 1.000 ± 0.000 |
| M3 色彩 → 仅全局色相 | 0.836 ± 0.006 | 0.000 ± 0.000 | 0.911 ± 0.004 | 1.000 | 1.000 | 0.000 | 0.000 | 1.000 ± 0.000 |
| M3 去除布局信号 | 0.714 ± 0.021 | 0.000 ± 0.000 | 0.833 ± 0.014 | 1.000 | 1.000 | 0.000 | 0.000 | 1.000 ± 0.000 |
| M3 去除色彩信号 | 0.695 ± 0.006 | 0.000 ± 0.000 | 0.820 ± 0.004 | 1.000 | 1.000 | 0.000 | 0.000 | 1.000 ± 0.000 |
| M3 去除文本信号 | 0.839 ± 0.010 | 0.000 ± 0.000 | 0.912 ± 0.006 | 1.000 | 1.000 | 0.000 | 0.000 | 1.000 ± 0.000 |
| M3 去除时间信号 | 0.891 ± 0.006 | 0.000 ± 0.000 | 0.942 ± 0.004 | 1.000 | 1.000 | 0.000 | 0.000 | 1.000 ± 0.000 |

完整 17 行消融表见 [`benchmarks/results/ablation.md`](benchmarks/results/ablation.md)。

### 检测边界

960 组样本中有 384 组存在版本漂移，漏检 39 组。

- 30 组只有位图过时，标签换成了等宽词，例如 `Urban` 换成 `Water`。源文件和矢量图已经一致。这类差异需要 OCR 或位图内嵌时间戳才能进一步辨认。
- 8 组字号增大了 2 pt，差异落在单格膨胀的容差内。
- 1 组改为相邻色相，变化仍在 ±30° 以内。

---

## v2 流式核心性能对比（vs 冻结参考版 v1）

v2 核心采用 `zlib.decompressobj()` 逐行流式解压、稀疏零游程精确 PNG 反滤波（Paeth/Up/Sub）、相同行 O(1) 缓存与背景游程跳过，在保持与冻结参考版 **16,320 次评估 0 差异（逐比特一致）**的前提下实现显著加速与百倍内存压缩：

<img src="docs/figures/Fig2_perf.png" alt="v1 参考版与 v2 流式核心耗时与峰值内存对比" width="100%"/>

| 负载 | v1 参考版 | v2 流式核心 | 收益 | 一致性 |
|---|---:|---:|---:|---|
| `examples/broken`（6 图 17 文件） | 12.21 s | **1.37 s** | **8.9× 提速** | 完全一致 |
| `examples/healthy`（4 图 13 文件） | 12.61 s | **2.46 s** | **5.1× 提速** | 完全一致 |
| `seed0` 的 `mpl` / `draw.io` 图件包 | 0.69 s / 0.58 s | **0.072 s / 0.065 s** | **9.6× / 8.9× 提速** | 逐比特一致 |
| 全量 960 个 bundle 解析 CPU | 1,798.0 s | **285.4 s** | **6.3× 提速** | **0 / 16,320 差异** |
| 峰值内存：`Fig2.png`（`4296×1440`） | 477.0 MB | **1.35 MB** | **353× 内存降低** | 逐比特一致 |
| 峰值内存：`mpl` / `draw.io` 包 | 87.7 MB / 68.8 MB | **1.33 MB / 1.03 MB** | **66× / 67× 降低** | 逐比特一致 |

---

## 纯前端离线演示（`space/`）

在仓库根目录启动本地静态网页（不上传用户文件，无远程服务）：

```bash
python -m http.server 8000 --bind 127.0.0.1 --directory space
```

访问 `http://127.0.0.1:8000`，将本地图表目录与 `.tex` 文件拖入页面。[JS 引擎](space/figrelease.js)与 Python 共享预设和审计规则。[Node 24 测试](tests/test_js_parity.py)核对两端共有的检查结果。只有 Python 会用 48 × 48 网格检查整幅画布的 `drift-layout`。

## 复现实验与贡献

```bash
python -m pip install -e ".[dev]"
python -m pytest
ruff check src tests benchmarks scripts
python scripts/make_examples.py
python benchmarks/generate.py --seeds 0 1 2 --bases 8
python benchmarks/run_ablation.py --engine core
python benchmarks/run_perf.py
python scripts/make_figures.py
```

## 常见问题

- **有效 DPI 过低：**按真实印刷宽度计算需要的像素数，从原始可编辑图重新导出；只修改文件头 DPI 不会增加图像实际分辨率。
- **空目录或路径不存在：**检查输入是否有效，并为图件使用如 `Fig1.png` 的图号命名。
- **期刊预设不适用：**用 `figrelease presets` 查看预设，或传入 `--width 88mm`。阈值及版宽是初始参考，最终以期刊实际规范为准。
- **版本漂移误报：**结合看板与人工视觉复核。基准测试是受控缺陷注入数据集，不代表对任意图表的保证。

提交问题时请给出最小图件样例、实际结果和预期结果。开发时保持[冻结参考版](benchmarks/reference/figrelease_ref/)与[工程约束](AGENTS.md)。

## 发布前验证

<img src="assets/badges.zh-CN.svg" alt="figrelease 1.0.0 · Python · 标准库 · Ruff">

在独立环境中，从干净的仓库根目录运行。完整平台组合见 [CI 配置](.github/workflows/ci.yml)。

浏览器逻辑一致性测试还需要 Node.js。

```bash
python -m pip install ".[dev]" build "ruff==0.17.8"
ruff check .
ruff format --check .
python -m pytest -v
python -m build
python tools/check_release.py dist
```

## 开源协议

MIT — 详见 [LICENSE](LICENSE)。
