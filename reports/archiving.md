# 研发记录的保存与复核

公开发布只包含按字段筛选的统计表、协议、研究侧代码和文档。以下工具供在本地保存自有实验使用。离线复算不需要任何归档文件。原始轨迹、控制器与认证材料不得放入公开数据目录。

## 研发过程中

[被动监听](../analysis/passive.py)从工作区采集文件摘要、变化、依赖和冻结标记。它不向作者注入额外指令。保留 `private/evolution` 及其对象库、环境记录、登记清单和会话索引。按[复跑说明](astra_reproduce.md)开启监听并等待归档。只在会话退出并核对冻结记录后处理后续文件。

[版本库](../analysis/version_bank.py)以文件和运行时摘要标识版本。[源码时点分析](../analysis/source_timing.py)区分第一次被动采到相符代码和首次看到登记摘要的时间。采样可能错过短暂编辑。登记资格、作者可见回显、正式提交和事后复测各自独立记录。

## 归档分层

|范围|工具|操作边界|
|---|---|---|
|开发阶段的重复 PNG|[development_images.py](../analysis/development_images.py)|仅对已退出并完成冻结核验的会话，以相对链接指向本会话字节相同的原生帧|
|正式运行的重复帧和传输记录|[archive_frames.py](../analysis/archive_frames.py)、[archive_transport.py](../analysis/archive_transport.py)、[archive_calls.py](../analysis/archive_calls.py)|由队列按顺序执行并校验，保留每局链接和重建清单|
|正式运行的无损压缩|[closed_png.py](../analysis/closed_png.py)|只对已有归档索引且满足条件的正式成功局打包，保留边界局及异常样本|
|事后复测|[replay_archive.py](../analysis/replay_archive.py)、[replay_cold.py](../analysis/replay_cold.py)|第一层在同一次复测中去重，第二层对完成去重的复测帧可逆压缩|

处理前先备份，停止同一数据集的其他归档、恢复和采样写入。保留 `runtime/archives`、`private/development_images`、`private/retro-archive`、`runtime/replay-cold`、会话树、回执和清单的相对位置。恢复前确认可用磁盘能容纳展开后的文件。

[帧编解码器](../analysis/frame_pack_probe.py)对支持的 PNG 逐帧测试字节一致性，保留原件或使用差分。打包写入后重开并按摘要逐项核对。运行时请保存 Python、zlib、NumPy 和 zstandard 版本。此次本地编解码环境为 Linux、Python 3.13.12、zlib 1.3.1、NumPy 2.5.2、zstandard 0.24.0。公开代码保留编解码核心，去掉早期实验的私有会话目录映射和旧批次专用处理入口。

## 检查与恢复示例

以下示例在项目根目录执行，要求对应本地会话已完成第一层归档。读取者可使用自己的标签替换示例编号。仅检查计划和当前状态时执行下列命令。

```bash
TAG=A-I08-01
python3 -B analysis/closed_png.py plan "$TAG"
python3 -B analysis/closed_png.py verify "$TAG"
python3 -B analysis/replay_cold.py verify
```

新做的普通复测可以没有追加对照表。公开版对缺失的可选追加表跳过处理。归档前请先核对本地复测列表和首层清单。需要实际压缩时，对相应工具使用 `apply` 并另行执行 `verify`，核对完整退出状态。两类工具写入时都会在确认可恢复后移除相应的热存副本。

恢复时从外层开始。对正式运行先用 `python3 -B analysis/closed_png.py restore "$TAG"` 恢复 PNG 和相对链接，再按 calls、transport、frames 顺序使用第一层工具的 `restore` 命令。事后复测先执行 `python3 -B analysis/replay_cold.py restore`，再核对第一层 `replay_archive.py verify`。同一时间只允许一个写入者。需要还原开发阶段重复图片时可独立执行下列命令。

```bash
runtime/rax/envs/host/bin/python analysis/development_images.py "$TAG" restore verify
```

[公开测试](../tests/test_calibration.py)使用合成字节检查可逆编解码和损坏拒绝，另外测试预算表配置核对及统计表不一致时的拒绝行为。原始归档未公开，读者无法用这些测试独立确认历次归档内容。

[研究报告](astra.md) · [数据字典](../data/astra/README.md)
