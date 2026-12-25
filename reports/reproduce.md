# 复核与新会话实验

**复核已发布统计**

在仓库根目录执行 `python3 analysis/verify.py`。该脚本逐会话校验用量、步骤、提交状态、正式布局覆盖、干预文件摘要及诊断配对。数据与配置的文件校验使用 `sha256sum -c SHA256SUMS`。绘图入口见[首页](../README.md)。

**从公开来源建立仿真环境**

在独立 Linux 用户环境中准备 NVIDIA EGL、Git LFS、bubblewrap、非特权用户命名空间、Python 3、Node.js、npm、ripgrep 及可用的 Codex ChatGPT 登录。原实验使用 RTX 4090 D。保持克隆目录名为 cap_round3，隔离补丁依赖该名称。上游安装会下载软件、资产和演示。每个新会话的启动检查要求分区至少 55 GiB 可用空间，实际占用受观测及控制频率影响。

```bash
bash scripts/setup.sh
bash scripts/development_demos.sh click_mouse hammer_nail
runtime/rax/envs/host/bin/python scripts/pilot.py bucket2 prep-check --prepare-only
```

启动新会话会消耗已登录 Codex 的用量。每次使用新标签。以下示例完成一轮提桶研发，研究侧再读取该机器上生成的原件。

```bash
runtime/rax/envs/host/bin/python scripts/pilot.py bucket2 fresh-B02-01
runtime/rax/envs/host/bin/python analysis/ledger.py
runtime/rax/envs/host/bin/python analysis/rehearsals.py
runtime/rax/envs/host/bin/python analysis/frozen_audit.py
```

本地结果生成在 runs、runtime 和 eval。公开快照保存在 data。不要公开运行目录。启用官方 Code Mode，单探索环境，公开任务说明，RGB-D，三张演示末帧，零完整专家轨迹，外部感知、评审和子代理关闭。四个正式 worker 在三个种子上各覆盖 50 个布局。原作者指令仍提到 Gemini，实际工具契约关闭该服务。

[首批配置](../configs/pilot.json)与[扩展配置](../configs/pilot_extension.json)中的已测标签为 bucket2、ipad2、bucket4、tongs4、hammer4、mouse2、ipad4。复做过程保留未交付及执行错误，禁止研究者替作者选择程序。原实验的非 GPU 上游测试有 843 项通过、3 项失败、6 项跳过、24 项未选，失败涉及路径和隔离断言。GPU 测试 24 项通过。本机补丁收窄了研发环境的文件可见范围。新机器需自行复查隔离和硬件条件。

**下一阶段设计**

[八局筛选](../configs/screen.json)保留五项任务，额外重复双臂解锁和鼠标。另用四局上限在双臂解锁和提桶上安排各五个新作者，固定随机种子 2026122503。原版 rax 为对照，early 提前展示排练技能中的建议，flex 允许直接互动后在尚未确认手动成功时自动化，both 合并两项改动。plain 使用普通编程指令并保留机器人与感知接口材料。主指标按分配计算交付得分，次指标包括修订复验、手动成功、实际用量与物理步数。任务内比较，每任务等权。每格仅一位作者，结论限于开发筛选。

```bash
for method in rax plain early flex both
do
  runtime/rax/envs/host/bin/python scripts/pilot.py ipad4 "prep-$method-i4" --method "$method" --prepare-only
  runtime/rax/envs/host/bin/python scripts/pilot.py bucket4 "prep-$method-b4" --method "$method" --prepare-only
done
runtime/rax/envs/host/bin/python scripts/workflow_plan.py
```

核验十个准备工作区后，按[分配顺序](../configs/workflow.json)逐个启动。首项为 `runtime/rax/envs/host/bin/python scripts/workflow_plan.py --run D01`。用量计入全部尝试。公开配置省略留出集名称，重算了相关文件摘要，计划中的开发任务、组别与顺序保持一致。

诊断脚本依赖本地原始程序包与指定标签。仅核对已公布的诊断数值时使用离线复算入口。该项目只涉及仿真。
