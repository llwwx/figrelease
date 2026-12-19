<div align="center">

# `figrelease`

**零运行时依赖的科研论文投稿前跨格式图表包与版本漂移审计工具。**

[![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-36507a.svg)](pyproject.toml)
[![Zero Dependencies](https://img.shields.io/badge/dependencies-0%20runtime-2a8c82.svg)](pyproject.toml)
[![License: MIT](https://img.shields.io/badge/license-MIT-6b7385.svg)](LICENSE)

[English](README.md) · **简体中文** · [纯前端浏览器演示 (`space/`)](space/index.html)

<br/>

<img src="docs/figures/dashboard_broken.svg" alt="figrelease 对 examples/broken 生成的 SVG 验收看板" width="100%"/>

</div>

---

## 为什么需要 `figrelease`？

在论文修回与终稿（camera-ready）提交阶段，图表包经常出现 LaTeX 编译和常规 DPI 检查脚本都发现不了的隐蔽故障：

- **跨格式版本漂移**：修改了 `Fig1.py` 或 `Fig4.drawio` 后只重新导出了 PNG，漏掉了 EPS/PDF，导致手稿 PDF 与期刊排版包暗中提交了**两个不同版本的图**。
- **虚假 DPI 文件头**：PNG `pHYs` 或 TIFF 标签写着 `800 dpi`，但实际像素只有 `900 px`，放进 `7.16 in` 的 `\textwidth` 跨栏图后，真实印刷分辨率仅有 **`125.7 dpi`**。
- **伪矢量包装**：把低清位图套壳塞进 `.eps` 或 `.pdf`，单靠扩展名检查完全漏网。
- **文件系统 `mtime` 不可靠**：`git checkout`、解压压缩包、Overleaf 同步或 `optipng` 压缩都会改写 `mtime`，纯 `mtime` 策略在基准测试中会导致 **50% 干净图表包误报**，且在检出后失效。
- **手稿闭环与命名失配**：`\includegraphics` 缺图、强行指定非等比 `width=`+`height=` 拉伸变形、缺少可编辑源文件、编号冲突（`Fig5.png` 与 `fig_05.png`）、孤儿图与含空格文件名。

`figrelease` 仅使用 **Python 标准库**（无需 Pillow、Ghostscript、Poppler 或 NumPy），一站式审计整个图表目录与 `.tex` 手稿。

---

## 快速上手

```bash
# 本地安装
pip install -e .

# 审计健康示例（严格模式，任何 WARN 视为失败）
figrelease audit examples/healthy/figures --tex examples/healthy/manuscript.tex --strict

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

退出码约定：`0` = 通过，`1` = 存在 `FAIL`（或 `--strict` 下存在 `WARN`），`2` = 参数错误。

健康示例看板（`examples/healthy`，`--strict` 下 `0 FAIL, 0 WARN -> PASS`）：

<img src="docs/figures/dashboard_healthy.svg" alt="figrelease 对 examples/healthy 生成的 SVG 验收看板" width="100%"/>

---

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

在覆盖 4 类制图生态（`mpl`、`drawio`、`ai`、`rs`）、18 种内容变异及 3 类导出时间线（同会话、`git checkout`、文件同步/压缩触碰）的 **960 个 bundle（3 组随机种子）** 上完成全量消融（阈值仅在 `seed0` 上标定，`seed1, seed2` 严格留出验证）：

<img src="docs/figures/Fig1_ablation.png" alt="960-bundle 消融结果与 18 类变异的五维信号归因热图" width="100%"/>

| 配置 | 漂移召回 (R) | 漂移误报 (FPR) | 漂移 F1 | 伪矢量 R | 低清 R | 低清 FPR | 槽位 FPR | 干净通过率 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| **Full model（完整模型）** | **0.898 ± 0.006** | **0.000 ± 0.000** | **0.946 ± 0.004** | **1.000** | **1.000** | **0.000** | **0.000** | **1.000 ± 0.000** |
| *留出验证集 (`seed1, seed2`)* | *0.902 ± 0.004* | *0.000 ± 0.000* | *0.949 ± 0.002* | *1.000* | *1.000* | *0.000* | *0.000* | *1.000 ± 0.000* |
| M1 → 精确文件名、无 TeX 宽度 | 0.849 ± 0.004 | 0.000 ± 0.000 | 0.918 ± 0.002 | 1.000 | 0.969 | 0.941 | 0.396 | 0.000 ± 0.000 |
| M2 → 文件头 DPI、仅看后缀 | 0.898 ± 0.006 | 0.000 ± 0.000 | 0.946 ± 0.004 | 0.000 | 0.479 | 0.459 | 0.000 | 0.521 ± 0.039 |
| M3 → 仅比对 `mtime` | 0.695 ± 0.028 | 0.167 ± 0.000 | 0.715 ± 0.018 | 1.000 | 1.000 | 0.000 | 0.000 | 0.500 ± 0.000 |
| M3 布局 → 仅全墨网格 | 0.854 ± 0.004 | 0.000 ± 0.000 | 0.921 ± 0.002 | 1.000 | 1.000 | 0.000 | 0.000 | 1.000 ± 0.000 |
| M3 色彩 → 仅全局色相 | 0.836 ± 0.006 | 0.000 ± 0.000 | 0.911 ± 0.004 | 1.000 | 1.000 | 0.000 | 0.000 | 1.000 ± 0.000 |
| M3 去除布局信号 | 0.714 ± 0.021 | 0.000 ± 0.000 | 0.833 ± 0.014 | 1.000 | 1.000 | 0.000 | 0.000 | 1.000 ± 0.000 |
| M3 去除色彩信号 | 0.695 ± 0.006 | 0.000 ± 0.000 | 0.820 ± 0.004 | 1.000 | 1.000 | 0.000 | 0.000 | 1.000 ± 0.000 |
| M3 去除文本信号 | 0.839 ± 0.010 | 0.000 ± 0.000 | 0.912 ± 0.006 | 1.000 | 1.000 | 0.000 | 0.000 | 1.000 ± 0.000 |
| M3 去除时间信号 | 0.891 ± 0.006 | 0.000 ± 0.000 | 0.942 ± 0.004 | 1.000 | 1.000 | 0.000 | 0.000 | 1.000 ± 0.000 |

完整 17 行消融表见 [`benchmarks/results/ablation.md`](benchmarks/results/ablation.md)。唯一未检出的边界情况集中在：仅位图过时且单个词被替换为等宽词（无 OCR 条件下的物理下界，30 例）以及 1 格膨胀容差内的轻微字号微调（8 例）。

---

## v2 流式核心性能对比（vs 冻结参考版 v1）

v2 核心采用 `zlib.decompressobj()` 逐行流式解压、稀疏零游程精确 PNG 反滤波（Paeth/Up/Sub）、相同行 O(1) 缓存与背景游程跳过，在保持与冻结参考版 **16,320 次评估 0 差异（逐比特一致）**的前提下实现显著加速与百倍内存压缩：

<img src="docs/figures/Fig2_perf.png" alt="v1 参考版与 v2 流式核心耗时与峰值内存对比" width="100%"/>

| 负载 | v1 参考版 | v2 流式核心 | 收益 | 一致性 |
|---|---:|---:|---:|---|
| `examples/broken`（6 图 17 文件） | 12.21 s | **1.37 s** | **8.9× 提速** | 完全一致 |
| `examples/healthy`（4 图 13 文件） | 12.61 s | **2.46 s** | **5.1× 提速** | 完全一致 |
| 全量 960 个 bundle 解析 CPU | 1,798.0 s | **285.4 s** | **6.3× 提速** | **0 / 16,320 差异** |
| 峰值内存：`Fig2.png`（`4296×1440`） | 477.0 MB | **1.35 MB** | **353× 内存降低** | 逐比特一致 |
| 峰值内存：`mpl` / `draw.io` 包 | 87.7 MB / 68.8 MB | **1.33 MB / 1.03 MB** | **66× / 67× 降低** | 逐比特一致 |

---

## 纯前端离线演示（`space/`）

直接打开 [`space/index.html`](space/index.html) 即可在浏览器中拖入本地图表文件夹与 `.tex` 手稿进行纯客户端审计（零上传、零依赖）。JS 引擎 [`space/figrelease.js`](space/figrelease.js) 与 Python 核心共享预设、规则与视觉规范，并通过 Node 24 在 [`tests/test_js_parity.py`](tests/test_js_parity.py) 中持续验证等价性。

## 开源协议

MIT — 详见 [LICENSE](LICENSE)。
