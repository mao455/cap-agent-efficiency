# 公开数据

各表以 `tag` 关联到一次研发尝试。数字后缀区分独立会话。CSV 为 UTF-8，首行为列名。空字段表示该项缺失或不适用。布尔值为 True 和 False。所有计数保留失败尝试。

|表|数据行|字段含义|
|---|---:|---|
|[ledger.csv](ledger.csv)|8|七位作者和一次启动失败。n 是探索上限，budget_charged 为已扣局数。submitted_sha 是提交包摘要。formal_done 是已完成的正式局数。success_rate 条件于完整正式批次，delivery_score 对未交付计零。wall 字段以秒计|
|[calls.csv](calls.csv)|858|每个会话按去重后的模型响应编号 ordinal。输入含缓存读取，输出含推理输出。total_tokens 为 CLI 报告的总数。未缓存输入为 input_tokens 减 cached_input_tokens|
|[episodes.csv](episodes.csv)|772|交互、排练、正式验收分别为 interactive、rehearsal、formal。layout 在各自分区内编号。steps 为控制步，fixed_preroll 为固定前滚，physics_s 仅计算控制步。complete 为任务完成标志，reason 表示进程退出原因|
|[rehearsals.csv](rehearsals.csv)|7|首次排练的局序从 1 开始，remaining 表示该局启动后的剩余局数。revised_and_retested 表示有两个不同版本接受过排练。from_first_rehearsal 用回执时间分配用量|
|[p1_guidance.csv](p1_guidance.csv)|7|mode_order 用 I、R 表示交互与排练。remaining_at_detail 是完整排练技能首次可见时未启动的局数。decision 字段来自人工核对的关键分配决策，空值不代表否定|
|[loader_probe.csv](loader_probe.csv)|16|八份登记版本各两个运行条件。reached_initialize 只表明到达握手，不能证明控制程序能完成任务|
|[p1_diagnostic_d01.csv](p1_diagnostic_d01.csv)|18|两份未交付程序的事后开发集复测。released 为原加载器，module_registry 为临时登记模块的加载器。program_sha 与 plan_sha 对应登记包及诊断设计|

公开表格去除了对话、账户、工具原文、原始响应标识、绝对时间、私有工作区路径及评测内部物理状态。离线复算能验证发布表的完整性和统计关系。逐行审阅作者原话或重放原控制器需原始私有材料。研究作者不得将本目录作为独立评测代理的输入。
