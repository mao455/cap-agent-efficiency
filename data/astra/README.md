# Astra 开发校准数据字典

这组表覆盖 [Astra 队列](../../configs/astra_calibration.json)全部 11 场与 [E1](../../configs/efficiency.json) 第一场。表中 A 开头的记录属于校准，E 开头的记录属于 E1。每个 `tag` 对应一场从零启动的独立会话。同一任务的重复作者可以遇到相同的正式布局。按任务划分训练集和测试集时，应将同一任务的所有会话、版本和衍生干预分在同一侧。

|文件|行数|每行代表什么|连接键|
|---|---:|---|---|
|[sessions.csv](sessions.csv)|12|一次研发及其冻结验收|tag|
|[usage.csv](usage.csv)|1010|一条有用量记录的模型回执|tag, ordinal|
|[episodes.csv](episodes.csv)|1908|一次交互、排练或正式运行|tag, collection, layout|
|[milestones.csv](milestones.csv)|12|首次交互成功至提交的资源差额|tag|
|[events.csv](events.csv)|120|交互结束、排练结束或接受提交时的累计成本|tag, ordinal|
|[confirmations.csv](confirmations.csv)|12|首次明确收到提交资格反馈后的增量|tag|
|[source_timing.csv](source_timing.csv)|11|首次捕获匹配源码到登记回显的区间|tag, sha|
|[coverage.csv](coverage.csv)|78|固定复测集合中抽取 k 局的组合计数|panel, tag, sha, k|
|[versions.csv](versions.csv)|21|一次可复测的程序版本|tag, sha|
|[replays.csv](replays.csv)|152|一个版本在一个开发布局上的复测|tag, sha, layout|
|[extension.csv](extension.csv)|48|两个固定版本在追加布局上的配对复测|tag, sha, layout|
|[probe.csv](probe.csv)|32|一次施加定位缺测干预的副本运行|tag, role, layout|

**正式运行与成本**

- `sessions` 记录模型、CLI、推理强度和分组。`n` 为分配预算，`budget_charged` 为实际计费局数。交互与排练共用预算。`registered` 为登记数，`submitted_sha` 连接作者选中的版本。`by_seed` 按种子 0、1、2 列出各 50 局的通过数。`formal_errors` 和 `formal_infrastructure_errors` 记录运行异常，任务未达标另计。
- `usage` 的 `ordinal` 从 1 开始，按会话内回执顺序编号。未缓存输入为 `input_tokens - cached_input_tokens`。推理输出已包含在 `output_tokens` 内。`total_tokens` 为输入与输出之和。公开表不包含原始请求、图像、响应标识和对话文本。
- `episodes` 中 `collection=0` 的 108 局包括 38 局交互和 70 局排练，`collection=1` 的 1,800 局用于正式验收。正式 `layout = 50 × seed + reset - 1`。`steps` 为控制步，`physics_s` 按每步 0.02 秒换算。`fixed_preroll` 单列。研发成功用 `complete`，保留 `native_success` 供核对。正式通过按 `outcome=success` 计。空值表示该字段无记录或不适用。
- `development_wall_so_far` 和 `formal_wall_s` 分别为研发和正式运行的墙钟秒数，包含等待。`milestones` 的 `output_at_first_win`、`output_at_submission` 是两个事件时点的累计输出。`later_*` 是区间增量。图中每场占比为 `later_output / output_at_submission`，先逐场计算再取中位数。

**研发过程的时间边界**

- `events.ordinal` 为会话内事件序号，与 `usage.ordinal` 含义不同。前 n 行依次对应开发布局 0 至 n−1，最后一行是提交。每行的 `responses` 是该时点已有的回执数，用来在用量表中截取前缀。累计值不能跨事件求和。`elapsed_s` 为累计墙钟时间，`tool_union_s` 为有明确起止标记的工具时间区间并集。模型纯推理时间不可得。
- `qualifying` 反映排练是否满足登记程序的提交资格要求，`task_complete` 反映该局任务是否成功。只有排练事件可以赋予程序资格。`sha` 在排练和提交时关联版本，交互时留空。
- `confirmations.first_sha` 仅记录公开工具明确回显排练合格的第一个版本。`extra_output` 与 `extra_uncached` 从确认后第一条模型响应之前累计到提交。`first_proof_to_submission_s` 使用回显时间为起点。空值表示缺少可核实的明确回显，作者仍可能自行推断。原始对话留在本地，公开表支持核对版本和统计，无法重建回显文本。
- `source_timing` 只覆盖可以匹配被动快照的登记版。`source_*` 和 `receipt_*` 为两端累计读数，`steps`、`output_tokens`、`wall_s` 和 `tool_union_s` 为区间增量，`closures` 为期间判定结束的局数。快照采样有时间间隔。

**版本与事后结果**

`versions` 的 `kind` 区分登记版 registered、被动捕获版 observed 和日志重建版 reconstruction。`time_basis` 分别标注摘要首次可见、被动快照或依据 MCP 记录推定的时点。表中 `elapsed_s`、回执数、未缓存输入、输出、交互局数、排练局数和控制步均按该时点累计。登记与最终提交可能相隔多局。快照无法覆盖每次编辑，重建版本也不保证当时有提交资格。

19 个版本各完成 8 局。另两个草稿的 `posthoc_completed` 为 0，`posthoc_wins` 留空。已完成 8 局且全部未通过的版本才记 0 胜。

`coverage` 以程序首次排练合格的顺序选版。若 n 个固定布局中 w 个成功，全部 k 局均成功的组合数为 C(w,k)，总数为 C(n,k)。只在固定面板含失败时，才计算漏检比例和首局已过条件下的漏检比例。`expected_steps_no_early_stop` 为均匀抽取 k 局且不提前停止时的平均控制步数。

复测均在冻结后进行。常规面板使用开发集合 0 的布局 211 至 218，追加面板使用[另定的 24 个布局](../../configs/paired_extension.json)。`clean` 标记执行是否正常，`success` 标记是否完成任务，`seconds` 为运行用时。`motion_sha` 供同任务同布局下比较运动请求。相同摘要只能说明所比较的请求序列相同。

`probe` 的 `source_sha` 指向原版，`sha` 指向干预副本。`role` 区分早稿和提交版。`delivered` 核对[干预](../../configs/localization_probe.json)是否生效，`masked_motion` 为干预后的运动摘要。所有复测结果和 `posthoc_*` 字段都属于未来信息，不能作为当时的模型输入或计入正式成绩。

[离线校验代码](../../analysis/verify_astra.py) · [研究报告](../../reports/astra.md) · [复算与复跑](../../reports/astra_reproduce.md)
