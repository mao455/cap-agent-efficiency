# Astra 校准的复算与复跑

[本次报告](astra.md)覆盖全部 11 场校准和首场 E1 四局实验。仅核对论文数字时可离线操作。启动独立研发会消耗 Codex 额度和本机仿真资源，得到的是新的独立样本。

## 用公开表复算

从一个空目录取得项目。在项目根目录执行后续命令。Python 3.10 及以上的标准库即可运行两份校验器，需保留断言。

```bash
git clone https://github.com/mao455/cap-agent-efficiency.git cap_round3
cd cap_round3
sha256sum --quiet -c SHA256SUMS
python3 analysis/verify_astra.py
python3 analysis/verify.py
```

[校验器](../analysis/verify_astra.py)按[数据字典](../data/astra/README.md)核对分配、公开文件摘要、逐次用量、各局成本、正式布局、版本与提交摘要的对应关系。校准组预期正式通过 1,647/1,650，共 938 条回执，从首次成功到提交的输出占比中位数为 71.46%。E1 首场另计 150/150、72 条回执。校验器会重算 120 个事件的累计回执用量、19 组完整版本复测和 78 行验证覆盖统计。追加布局配对比较应有 6 次改善和 0 次退步。最后一条命令单独核对历史 P1。

在安装 Matplotlib 3.10.8 的 Python 环境中运行 `python3 analysis/astra_figure.py` 可重绘[总体成本图](figures/astra_costs.pdf)和[解锁对比图](figures/astra_unlock.pdf)的 PDF 与 PNG 两种格式。不同字体、后端或依赖版本可能改变文件摘要，应先校验后重绘。

以上检查可以复算公开数字和表间关系。原始会话、图像、工作区、程序包、模型请求标识和登录资料保留在本地。公开表无法独立复核原始模型响应或逐字节重建当时的控制程序。

## 在新环境开展独立研发

本次采用单张 RTX 4090 D。需要 Linux x86-64、NVIDIA EGL、可用的非特权用户命名空间、bubblewrap、用户级 systemd、Git LFS、Node.js、npm、Python 3、curl 和 ripgrep。安装需要访问上游仓库、包源与官方演示。队列在安装后剩余空间至少 58 GiB 时启动首场，至少 105 GiB 时允许第二场并行。另需为归档和事后复测留出空间。

|组件|固定版本|
|---|---|
|RAX dexjoco/native|[4b577aa2ba0039ad01707ede236be9913274180e](https://github.com/robot-agent-exploration/rax/tree/4b577aa2ba0039ad01707ede236be9913274180e)|
|DexJoCo|[8d23b0fab23b17a58c4b55f3942e17013aaf8267](https://github.com/brave-eai/dexjoco/tree/8d23b0fab23b17a58c4b55f3942e17013aaf8267)|
|官方演示|[125df5c1019e97503929ef1a0ad8f90373436afa](https://huggingface.co/datasets/DexJoCo/DexJoCo-Datasets-Raw/tree/125df5c1019e97503929ef1a0ad8f90373436afa)|
|Codex CLI|[0.180.0](../manifests/codex180/package-lock.json)|
|基础模型|[gpt-6.3-astra](../configs/astra.json)，校准含 9 场 xhigh 和 2 场 max，E1 使用 xhigh|

保持目录名 `cap_round3`，供[隔离补丁](../patches/astra-host.patch)识别。安装入口使用独立的 runtime。旧阶段的 setup 和 pilot 脚本只用于历史追溯。

```bash
bash scripts/setup_astra.sh
bash scripts/development_demos.sh click_mouse hammer_nail bimanual_hanoi
sha256sum --quiet -c manifests/astra.sha256
PY=runtime/rax/envs/host/bin/python
"$PY" -m pytest -q tests
```

[安装脚本](../scripts/setup_astra.sh)校验上游版本和资产，部署独立 CLI、主机和仿真环境，运行环境诊断。完整的 Astra 清单包括两个随 npm 安装的运行文件，须在安装后检查。无本地资格测试记录时，依赖它的测试会跳过。冷存编解码测试另需 NumPy 和 zstandard。若只需验证覆盖率计算，直接执行 `python3 analysis/verification_coverage.py --test` 即可。本次发布核对了已有研究环境和公开材料，未在另一台新机器上完整重装。

使用有权访问指定模型的 Codex ChatGPT 登录。若尚未登录，可运行 `runtime/codex180/node_modules/.bin/codex login` 选择 ChatGPT 登录。启动器通过私有 profile 引用默认登录位置。登录文件、profile 与运行产物都须留在本机。模型可用性仍取决于账户和服务。预检查本身不调用模型。

```bash
PY=runtime/rax/envs/host/bin/python
"$PY" scripts/calibration_queue.py --check
"$PY" scripts/efficiency_stage.py --check
```

在单独终端进入根目录，先执行 `runtime/rax/envs/host/bin/python analysis/passive.py --watch`。保持监听直到退出记录和最后一份快照写完。监听器只从研究侧采样，不修改任务指令。在另一终端选择以下一种运行方式。

- 完整队列使用 `bash scripts/start_calibration.sh`。该命令调度[全部 11 场](../configs/astra_calibration.json)，包含后面的 16 局与 max 分组。用 `tail -f logs/astra-queue.log` 查看进度。创建 `logs/hold-astra` 可让调度器在下次检查时停止派发，已运行的会话继续执行。
- 单场示例使用 `runtime/rax/envs/host/bin/python scripts/astra.py ipad8 A-DEMO-01 --episodes 8 --effort xhigh`。单场入口只执行研发与验收。请将它放在单独的检出目录中，队列会遍历已有的会话目录。

[回执检查](../scripts/receipts.py)根据配置、会话元数据、轮次记录和用量事件核对模型、CLI 和档位。出现协议偏差时，启动器记录异常并停止该场。队列对正常结束的会话检查冻结包、用量及正式布局，压缩并核验归档，生成 `archive-status.json` 和 `eval/astra/` 下的账本。后续独立阶段由 `runtime/rax/envs/host/bin/python scripts/efficiency_stage.py --watch` 调度。该阶段另行消耗额度，等待校准正常收尾后才派发[新任务](../configs/efficiency.json)。

## 冻结后在本机分析

以下流程需要完整的本地队列归档和被动记录。复测会启动仿真。先在开发集合上回放登记版本，再核对被动捕获的草稿，最后提取时点、动作与决策证据。

```bash
set -e
PY=runtime/rax/envs/host/bin/python
for script in retro version_bank replay_drafts evolution motion_evidence trajectory_costs source_timing decision_links visible_choices feedback_costs verification_coverage budget_review
do
    "$PY" "analysis/$script.py"
done
```

[配对扩展](../analysis/paired_extension.py)和[缺测实验](../analysis/localization_probe.py)绑定本次的特定程序摘要。新作者会生成不同版本，需独立预定新的对照程序与布局。对一份程序的多次复测不能增加独立作者数。将分析输出留在研究侧，避免将事后结果交给参加后续实验的作者。

如需压缩已完成的记录，请阅读[归档与恢复顺序](archiving.md)。

[返回首页](../README.md) · [上游与许可](../THIRD_PARTY.md)
