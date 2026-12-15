---
name: sci-data-viz
description: >-
  将 CSV/TSV/JSON/XLSX/SQLite 科研表格或数据库记录转换为可复核的发表级图件。
  当任务涉及科研数据可视化、分布、分组比较、相关、时间趋势、PCA、散点、箱线、
  热图、误差线、显著性、SD/SE/置信区间、色盲与灰度检查、期刊栏宽、PDF/SVG/高 DPI
  导出、图注或图与源数据一致性审计时使用。交付实际图件、绘图代码、双语图注、
  plot_data、数据快照、质量报告和独立复现入口。不用于机理图/示意图、PPT 美化、
  论文代写、图像后期、显微比例尺或从图片逆向取数。
---

# sci-data-viz

把科研数据做成**图上数值、统计标注和视觉编码均可回查源数据**的图件，而不是只给绘图建议。

## 0. 快速开始

赛事 Harness 中依次执行：

```bash
python /skills/weekly-skill/scripts/run_pipeline.py \
  --case /input/case.json --task /input/task.md \
  --out /app/output --work /app/work
python /skills/weekly-skill/scripts/validate_result.py \
  /app/output/result.json --case /input/case.json --out-dir /app/output
```

本地在 Skill 根目录运行相同模块时使用 `python scripts/run_pipeline.py ...`。脚本从 `__file__` 定位资源，不依赖当前工作目录。先读 `QUALITY_REPORT.md`、`REPORT.md` 和 `contract_check.json`，再决定是否用 `--plan plan.json` 微调。详细接口见 `README.md`。

## 1. 不可违反的规则

1. `/input/case.json`、`task.md` 和实际材料是唯一权威；字段、单位、样本、统计结果、软件状态和得分不得编造。
2. 数据字典中显式的 `kind/type` 优先于自动类型推断。数值 ID 需要数据特征证据；任务显式点名的科学变量可覆盖自动 ID 排除。
3. 不静默改数据：缺失不插补、重复保留并计数、离群标记不删除、哨兵值等待确认。原始文件保留哈希；`data_snapshot.csv` 保存实际用于分析的规范化值，解析失败单元格置空并记录原值。
4. 柱状图包含零基线；无序分类不用连线；相关热图固定 [-1,1] 并居中于 0；不同量纲变量不共享 ECDF 横轴；对数轴必须声明。
5. 误差线严格区分 SD、SE 和 95% CI。未明确要求显著性时只做描述性展示；数据驱动选变量后的显著性不得包装成预先指定的确认性证据。
6. 图注必须说明 n、缺失处理、单位或其缺失、统计方法、软件版本和复现入口。SD/SE/CI 不可定义时省略并说明。
7. `success` 仅用于产物、审计和契约均完成；有可用成果但存在缺口用 `partial`；无可用成果用 `failed`。早期失败也按 `output_contract` 输出，不得绕过契约。
8. 先保存真实部分成果再优化，不提交预制答案、官方案例结果或虚构对照分数。

## 2. 工作流

1. 完整读取 `case.json`、`task.md`、数据字典和实际文件，立即写入运行中的 `result.json`。
2. 运行管线：输入解析 → 保守规范化 → 图型推荐及拒绝理由 → 渲染 → 独立审计 → 契约装配。
3. 管线记录实际绘图数组及源行号到 `plot_data/fig*.json`。审计从 `data_snapshot.csv` 独立重算，检查预期图是否缺失、观测配对完整性、统计注释、时间、PCA、导出和图注。
4. 检查 `quality_report.json`。`fail` 必须修复或披露；显式要求的显著性、格式或统计量未实现时必须降为 `partial`。
5. 按原始 `output_contract` 构造 `result.json`。支持顶层别名、嵌套对象、数组元素、类型、枚举、必填字段和 `additionalProperties`；嵌套缺失不得从根对象借值。平台额外要求的 `case_id` 始终保留。
6. 运行 `validate_result.py`，退出码 0 才表示结构、占位符和产物检查通过。保留 `viz_result.json` 作为富证据，不用它替代契约结果。

## 3. 输出

`/app/output` 至少包括：

- `viz/fig*.{pdf,png,svg}`，以及任务要求的 EPS/TIFF；
- `plot_data/fig*.json`、`data_snapshot.csv`、`cleaning_rules.json`、`data_dictionary.json`、`qc.json`；
- `analysis_plan.json`、`stats.json`、`quality_report.json`、`QUALITY_REPORT.md`；
- `figure_manifest.json`（图件 SHA-256）、`run_env.json`、`code/make_figures.py` 及其完整运行资源；
- `REPORT.md`、`result.json`、`viz_result.json`、`contract_check.json`。

独立复跑命令：在输出目录执行 `python code/make_figures.py`。复现结果写入 `code/reproduced/`，其 `plot_data` 应与原运行一致。

## 4. 图型与统计

图型规则见 `references/chart-rules.md`。导出和编码见 `references/style-export.md`。契约与状态见 `references/output-contract.md`。

- 小样本连续分布优先单变量 ECDF；其他连续分布使用多面板直方图。
- 无序分组比较默认箱线/小提琴加原始散点；类别大于 8 时使用水平点图。
- 用户显式要求区间时补充均值区间图；SD、SE、CI 分别计算和审计。
- 多组正态诊断后的参数路线使用 Welch ANOVA 和 Welch t；其他情况使用 Kruskal–Wallis 或 Mann–Whitney。Holm 仅校正有效检验，失败检验保持 `None`，不占用有效检验索引。
- Spearman 使用平均秩处理并列值。PCA 是得分图，不称双标图；至少两个完整行、两个变量且总方差非零。

## 5. 异常处理

- 缺少数据、文件损坏、重名列或不支持的布局：按契约返回失败及实际证据。
- 缺少 Matplotlib：支持的直方图/散点保留 stdlib SVG，结果 `partial`；不再因环境信息采集二次崩溃。
- 缺少 SciPy：描述统计可继续；显式显著性请求未执行时 `partial` 并说明。
- 混合 naive/aware 时间统一为 UTC 排序；无时区值仅按 UTC 解释并写入图注。
- CJK 字体缺失、导出失败、类别过多、空完整行、零方差、n 不足均记录，不以空审计冒充成功。

## 6. 验证与边界

运行 `python scripts/selftest.py`。测试全部使用合成数据，覆盖 CSV、SQLite、JSON、稀疏 XLSX、 decimal comma、混合类型、时间、PCA、契约、独立复跑、重复运行、负例篡改和依赖缺失。测试证据目录可通过 `SCI_DATA_VIZ_TEST_ROOT` 指定。

依赖：Python 3.9+、NumPy、Matplotlib；SciPy 可选用于检验和精确分位数；pandas/openpyxl 为 XLSX 主路径，缺失时使用声明限制的 stdlib 回退。资源限制和提交说明见 `README.md`。本 Skill 不做实验设计、统计方法创新或特定期刊合规保证。
