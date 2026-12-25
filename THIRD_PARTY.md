# 上游来源与改动

- [RAX 论文](https://arxiv.org/abs/2610.22496)及 [dexjoco/native 固定提交](https://github.com/robot-agent-exploration/rax/tree/4b577aa2ba0039ad01707ede236be9913274180e)。引用和适配的原作者内容包括依赖锁、隔离补丁中的上下文、研发流程试验所需的匹配文本。上游采用 Apache 2.0，见[许可证](third_party/RAX-LICENSE.txt)和[版权说明](third_party/RAX-NOTICE.txt)。
- [DexJoCo 固定提交](https://github.com/brave-eai/dexjoco/tree/8d23b0fab23b17a58c4b55f3942e17013aaf8267)与[官方演示数据](https://huggingface.co/datasets/DexJoCo/DexJoCo-Datasets-Raw/tree/125df5c1019e97503929ef1a0ad8f90373436afa)。安装时从上游取得。仿真资产、数据及其他依赖分别遵循原有许可。
- 本项目修改了本地研发环境的路径隔离，提供了独立的指令干预和事后加载器诊断。原始基线沿用作者的控制、登记、排练、提交及验收逻辑。研究结果由本项目独立获得。
- Astra 阶段的[补丁](patches/astra-host.patch)在上述 RAX 提交上修改主机可见目录、内层 CLI 配置与模型检查。Codex CLI 从 npm 按[锁文件](manifests/codex180/package-lock.json)安装，仓库不分发 CLI 二进制文件。
