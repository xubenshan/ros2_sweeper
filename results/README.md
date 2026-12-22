# 验收报告与实验结果

本目录保留可审阅的报告、汇总表、单次运行的 `result.json` 和关键指标。
历史报告中的样本量、失败结论和性能限制均保留原样。

- [补扫重规划与覆盖余量实测（7a194fd）](gap-recovery-7a194fd/report.md)包含五场景 9 轮验收、3 轮双房间余量对照及客厅启动重试记录。
- [五场景清扫验收与双房间复测（adffdde）](regression-adffdde/report.md)记录了 90% 目标下的首轮结果、未通过原因和单独复测数据。
- [窄通道定位恢复与补扫复测](narrow-recovery-20261126/report.md)
- [仓库整理后仿真复测（2026-11-21）](sim-rerun-20261121-152814/report.md)包含五场景、重新构建和核心测试。
- [稳定源码恢复时验收（2026-11-21）](stable-20261121/report.md)：完整原始数据保留，包含未通过项。
- [任务管理与 baseline 验收](refactor-baseline-20261113/report.md)
- [逐场景 baseline 对比](refactor-baseline-20261113/experiments/comparison.md)
- [可选短直连实验](coverage-direct-20261116/report.md)
- [严格 A/B 对照](coverage-direct-20261116/strict-ab/ab-report.md)

## 原始数据归档

历史逐 pose 轨迹、规划器事件、运行日志、重复地图、临时脚本、源码快照和压缩包已移出仓库另行离线归档。
历史报告中以代码形式记载的这些路径表示当时的实验布局；当前保留的汇总和 `result.json` 可直接用于核对历史结论。

如需从离线归档恢复单个原始文件：

```bash
cd <项目目录>
cp -a <归档目录>/files/results/<实验目录>/<文件> results/<实验目录>/<文件>
```

## 后续实验

`results/.gitignore` 默认忽略详细日志、地图、轨迹与新实验的其他生成文件，只放行报告和约定的指标文件名。
需要提交额外证据时，先确认内容和体积，再用 `git add -f <具体文件>`，或为明确的验收目录添加例外。
完整保留例外目前包括 `stable-20261121/` 和 `sim-rerun-20261121-152814/`。不要将临时构建结果或整个原始实验目录批量强制加入 Git。
