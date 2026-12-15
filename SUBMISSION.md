# 参赛说明

## 好的任务

本 Skill 面向科研表格和数据库的可复核可视化：输入 CSV/TSV/JSON/XLSX/SQLite 与任务文本，输出实际 PDF/SVG/高 DPI 图件、双语图注、统计、源数据快照、绘图数组、质量审计和独立复现代码。它不处理机理图、PPT、图像后期或图片逆向取数。

## 做的工作

实现摄取、推荐、统计、渲染、审计和契约装配的模块化管线。修复原始方案中 JSON 分派、稀疏 XLSX 位移、decimal comma 错乘、Holm 索引、并列 Spearman、Welch 路线、空审计、时间/PCA 漏审、缺失 Matplotlib 二次崩溃及契约别名等问题。

新增规范化快照、完整散点源行与 Pearson 重算、PCA 全局坐标核验、时间一致性、SD/SE/CI 分离、有效-only Holm、数据字典类型优先、科学字段 ID 误判防护、嵌套 Schema 校验和异常路径契约输出。`code/make_figures.py` 携带完整资源，可独立复跑并比较实际绘图数据。

## 效果与证据

本地 33 项合成验收全部通过。CSV 案例 5 图、审计 `65/0/0`（pass/warn/fail）；时间+PCA 案例 3 图、审计 `37/0/0`。重复运行与独立复跑的 `plot_data` 一致；负例可检出观测篡改、散点漏点、Pearson 伪造、空审计和 PCA 坐标翻转。缺少 Matplotlib 或 SciPy 时保留可用成果并如实降级。

未运行官方固定案例或基础 Agent 对照，因此不声称官方得分、使用增益数值或 Concrete/Iris/Wine 成绩。评分证据和公平对照协议见 `references/evaluation.md`。公开作品地址见 `GITHUB_URL.txt`；链接有效性与最终附加分由评审核验。
