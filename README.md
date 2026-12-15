# sci-data-viz

面向“Research Data Visualization”固定 Harness 的文本型 Skill。职责是科研表格/数据库到实际图件、统计、审计和复现的完整交付；不处理机理图、PPT、图像后期或图片取数。

## 运行

```bash
python scripts/run_pipeline.py \
  --case /input/case.json --task /input/task.md \
  --out /app/output --work /app/work
python scripts/validate_result.py /app/output/result.json \
  --case /input/case.json --out-dir /app/output
```

本地可从 `examples/example_case.json` 与 `examples/example_task.md` 运行。`--data` 可覆盖 `case.json` 的数据文件，`--plan` 可覆盖图型列表或导出参数；其他输入仍来自原案例。

退出码：状态非 `failed` 且契约无缺口、无校验问题时为 0；`failed` 或契约缺口/校验问题为 2；未处理异常为 1。渲染或审计问题可将状态降为 `partial`，但只要未触发前述条件，主管线仍可正常退出并保留产物。验证器仅在结构、占位符和声明产物全部通过时返回 0。

## 目录

- `SKILL.md`：触发、执行顺序和不可违反的规则。
- `scripts/`：摄取、推荐、统计、渲染、审计、契约、主管线、验证和自测。
- `references/chart-rules.md`：图型、ID、探索和推断边界。
- `references/style-export.md`：编码、图注、字体、DPI 和尺寸。
- `references/output-contract.md`：状态、Schema 子集和复现证据。
- `references/evaluation.md`：评分证据与公平对照协议。
- `assets/palettes.json`：定性/连续/发散色板。
- `examples/`：纯合成接口示例，不含赛事答案。
- `SUBMISSION.md`：任务、工作、效果和限制说明。

## 依赖

Python 3.9+、NumPy、Matplotlib。SciPy 可选，用于 Shapiro–Wilk、Welch/Kruskal/Mann–Whitney、Holm 输入检验、t 区间和精确分位数。pandas/openpyxl 存在时作为 XLSX 主读取路径；否则使用支持单工作表 XML 和 A1 稀疏单元格的 stdlib 回退，复杂工作簿需要人工转换。无需网络。

## 本地验证

```bash
python scripts/selftest.py
# Windows 会话沙箱需要指定可写证据目录时：
# 设置 SCI_DATA_VIZ_TEST_ROOT 后再运行；默认使用系统临时目录。
```

2026-12-15 的本地运行通过 33 项合成验收。CSV 主案例生成 5 张图，审计 `65 pass / 0 warn / 0 fail`；时间+PCA 案例生成 3 张图，审计 `37 pass / 0 warn / 0 fail`。独立复跑的 `plot_data` 哈希与原运行一致。负例确认可检出观测篡改、散点漏点、Pearson 注释伪造、空审计和 PCA 分组坐标翻转。缺失 Matplotlib 时保留受支持 SVG 并返回 `partial`；缺失 SciPy 且用户要求显著性时同样降级。

这些结果不是官方 Concrete/Iris/Wine 案例成绩，也不是基础 Agent 对照实验。未运行官方 Harness。公开源码仓库为 `https://github.com/Lhkbg/sci-data-viz`；公开可访问性不等同于官方评分结果。

## 已知边界

统计实现是固定、可审计的通用路线，不替代实验设计和领域判断；数据驱动选变量不自动支持确认性推断。CVD/灰度是自动风险筛查，PDF 字体仍需必要的阅读器核验。复杂 XLSX、非 ISO 日期、语义不明的哨兵值和未声明时区需要人工确认。期刊合规只能按具体期刊另行核查。
