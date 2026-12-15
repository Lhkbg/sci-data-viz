# 输出契约、状态和复现

## 必需结果

`result.json` 必须含原 `output_contract` 的全部声明字段及平台要求的 `case_id`。`viz_result.json` 保存完整证据，但不能替代契约结果。

支持以下契约形式：JSON Schema 风格对象、字段到 schema 的映射、字段名列表、逗号或空白分隔的字段名字符串。JSON Schema 子集包括 `type`、`properties`、`required`、`items`、`enum` 和 `additionalProperties`。赛事要求所有声明字段均出现，因此校验不限于 `required` 数组。

## 映射原则

顶层字段可用规范化别名，例如 `main_result -> summary`、`charts -> figures`、`outputs -> artifacts`。嵌套对象和数组元素只从当前对象取值，禁止从根对象借用 `status`、`summary` 等字段填补缺口。无法映射或类型不符时记录 `contract_gaps` 并降为 `partial`，不得伪造数值。

`additionalProperties: false` 不允许契约外字段，但平台独立要求的 `case_id` 作为唯一例外保留。异常路径也使用同一契约适配器，列出实际存在的部分产物。

## 状态

- `success`：有实际图件，预期图与数值审计完整，契约无缺口，未缺少显式要求的统计或导出能力。
- `partial`：存在可用成果，但有渲染错误、审计失败、依赖缺失、显式要求未满足或契约缺口。
- `failed`：无可用图件或管线早期失败。仍保留真实 QC、日志和错误信息。

空 `plot_data`、预期图缺失、非 partial 图没有文件均属于审计失败。仅比较现存文件不能替代预期完整性检查。

## 复现证据

`data_snapshot.csv` 是实际分析所用的规范化快照；原始文件另存并记录 SHA-256。数值文本（包括 decimal comma 和千位分隔）在写快照前规范化，保证主运行、审计和独立复跑使用同一组值。

`plot_data` 保存数组、统计注释及源行号。散点审计独立重建全部有效观测及分组，检查漏点、配对和 Pearson r/p/n；PCA 使用载荷统一坐标符号；时间图重算 ISO 时间和值。

`code/make_figures.py` 与所需代码、色板、计划和快照一起交付。复现结果位于 `code/reproduced/`，其 `plot_data` 哈希应与原运行一致。
