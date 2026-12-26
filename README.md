# CaP Agent Efficiency

How efficiently can a coding agent develop a reliable robot controller for a new task?

**2026-12-26 · GPT-6.3 Astra 校准完成**　11 次独立研发覆盖 5 项 DexJoCo 操作任务。冻结程序在 1,650 局正式验收中通过 1,647 局。后续低预算组已核验一场四局双臂解锁，单独报告 150/150。每场由新会话从零开发，没有向作者传递往期程序。

[中文报告](reports/astra.md) · [复算和复跑](reports/astra_reproduce.md) · [数据字典](data/astra/README.md) · [逐场结果](data/astra/sessions.csv) · [归档与恢复](reports/archiving.md)

## 少探索几局，能少用多少推理？

双臂解锁的四局作者与两位八局作者相比，控制步比两场均值少 **51.4%**，输出 Token 多 **7.6%**。四局作者的输出量仍在两位八局作者之间。只有一次短预算实验，尚无法确定预算变化的平均影响。

![双臂解锁的三次独立研发，分别比较控制步和完整会话输出](reports/figures/astra_unlock.png)

[下载对比图 PDF](reports/figures/astra_unlock.pdf) · [查看 12 场的研发成本分解](reports/figures/astra_costs.pdf) · [逐局事件](data/astra/events.csv)

**离线复算**　Python 3.10 及以上，标准库即可。以下命令不启动仿真或模型。

```bash
git clone https://github.com/mao455/cap-agent-efficiency.git cap_round3
cd cap_round3
sha256sum --quiet -c SHA256SUMS
python3 analysis/verify_astra.py
python3 analysis/verify.py
```

|研究问题|代码和材料|
|---|---|
|如何按固定协议生成独立工作区并核对实际模型？|[启动器](scripts/astra.py) · [回执检查](scripts/receipts.py) · [校准分配](configs/astra_calibration.json)|
|怎样保留研发中间版本并测量其能力？|[被动采样](analysis/passive.py) · [版本库](analysis/version_bank.py) · [冻结后复测](analysis/retro.py) · [演化分析](analysis/evolution.py)|
|怎样分开当时可见的信息与事后收益？|[可见证据](analysis/astra_decisions.py) · [选择集合](analysis/visible_choices.py) · [延迟结果](analysis/decision_links.py) · [记账时点](analysis/feedback_costs.py)|
|修改在何种条件下改变程序行为？|[配对扩展](analysis/paired_extension.py) · [动作比较](analysis/motion_evidence.py) · [缺测对照](analysis/localization_probe.py)|
|如何核对源码首次出现、获得提交资格和验证覆盖范围？|[源码时点](analysis/source_timing.py) · [资格证据](data/astra/confirmations.csv) · [验证覆盖](analysis/verification_coverage.py)|
|预算如何影响研发？|[按分组汇总](analysis/budget_review.py) · [逐场账本](data/astra/sessions.csv) · [用量](data/astra/usage.csv) · [后续分配](configs/efficiency.json)|

**历史阶段**　[首六场 Astra 快照](https://github.com/mao455/cap-agent-efficiency/tree/4019527e60626c7dff3009a6fc9db8c8133b7d93)包含在本次校准统计中，请勿重复计数。[P1 报告](reports/pilot.md)和[原始发布版本](https://github.com/mao455/cap-agent-efficiency/tree/70970d5b5abe7bc0e5c4e604dcb25cf76883f4f8)保留早期小预算实验、执行器诊断和流程设计。P1 的模型、CLI 和预算均与 Astra 不同。两阶段分别复算。新实验请使用 [Astra 入口](reports/astra_reproduce.md)。

[上游来源与许可](THIRD_PARTY.md) · [校验清单](SHA256SUMS)
