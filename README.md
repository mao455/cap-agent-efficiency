# CaP Agent Efficiency

How efficiently can a coding agent develop a reliable robot controller for a new task?

本项目研究编程代理面对新操作任务时，如何分配推理、物理探索和程序验证预算。首版公开了使用 Codex 运行 RAX + DexJoCo 的低预算预实验、可复算数据和后续开发对照方案。

[中文实验报告](reports/pilot.md) · [数据字典](data/README.md) · [实验协议与复跑](reports/reproduce.md) · [图表 PDF](reports/figures/p1_verification.pdf)

**首批结果**　2026-12-25，七次独立研发覆盖五项任务，探索上限为两局或四局。五个提交各完成 150 局正式验收，均为 0/150。两次研发未能提交。另一次启动失败没有收到模型响应。六位作者把首次排练留到最后一局，一位没有排练。小样本还无法判断提前排练的净收益。

![左图按独立研发列出交互和排练顺序，右图显示同一程序更换加载器后的开发布局诊断](reports/figures/p1_verification.png)

**离线复算**

只需 Python 3.10 或更高版本。复算从七张 CSV 读取数据，不调用模型和仿真器。

```bash
git clone https://github.com/mao455/cap-agent-efficiency.git cap_round3
cd cap_round3
python3 analysis/verify.py
```

重绘图表需额外安装 Matplotlib。实测分析环境的依赖版本见 [analysis.txt](manifests/analysis.txt)。

```bash
python3 -m venv .venv
.venv/bin/python -m pip install matplotlib
.venv/bin/python analysis/p1_figure.py
```

|入口|用途|
|---|---|
|[会话表](data/ledger.csv) · [逐局表](data/episodes.csv) · [逐响应表](data/calls.csv)|核查交付、物理步数及推理用量|
|[环境安装](scripts/setup.sh) · [任务启动](scripts/pilot.py)|从固定版本建立原生仿真及独立工作区|
|[用量统计](analysis/ledger.py) · [冻结审计](analysis/frozen_audit.py)|分析新产生的本地原始记录|
|[普通组](scripts/controlled.py) · [指令干预](scripts/workflow_trial.py) · [分配表](configs/workflow.json)|比较研发指令和自动化时机|
|[初始化探针](analysis/loader_probe.py) · [独立仿真诊断](analysis/p1_diagnostic.py)|检查登记版的加载行为，仿真复跑需要相应的本地程序包|

公开快照只包含已核验的 P1 统计。八局筛选和两任务五组对照只发布设计。模型、视觉服务和运行环境与原论文存在差异。见[上游项目与许可说明](THIRD_PARTY.md)。
