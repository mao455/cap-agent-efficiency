# CaP Agent Efficiency

How efficiently can a coding agent develop a reliable robot controller for a new task?

**2026-12-25 · Astra 开发校准**　六次独立研发覆盖五项 DexJoCo 操作任务。六份冻结程序在 900 个正式布局中通过 899 个。每场分配八局探索，使用 GPT-6.3 Astra、xhigh 和 RAX Code Mode。只有双臂解锁完成了两次独立研发，其余任务的会话间稳定性仍待测量。

[中文研究报告](reports/astra.md) · [复算和复跑](reports/astra_reproduce.md) · [数据字典](data/astra/README.md) · [成本图 PDF](reports/figures/astra_costs.pdf) · [历史 P1](reports/pilot.md)

![六场研发在首次手动成功之前和之后的输出词元](reports/figures/astra_costs.png)

六场都在第一局手动完成任务。此后到提交仍用了提交前输出的 66.1% 至 78.5%，中位数为 71.9%。这段时间包括编写控制器、诊断和验证。要测量其中多少可以节省，需要让新的独立作者在较短预算下从零开始。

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
|预算如何影响研发？|[逐场账本](data/astra/sessions.csv) · [用量](data/astra/usage.csv) · [后续分配](configs/efficiency.json)|

**历史阶段**　[P1 报告](reports/pilot.md)和[原始发布版本](https://github.com/mao455/cap-agent-efficiency/tree/70970d5b5abe7bc0e5c4e604dcb25cf76883f4f8)保留早期小预算实验、执行器诊断和流程设计。P1 的模型、CLI 和预算均与 Astra 不同。两阶段分别复算。新实验请使用 [Astra 入口](reports/astra_reproduce.md)。

[上游来源与许可](THIRD_PARTY.md) · [校验清单](SHA256SUMS)
