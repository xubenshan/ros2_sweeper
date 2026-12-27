# 清扫实验与验收记录

[三张地图的清扫效果](../README.md#三张地图上的整图清扫) · [动态障碍回归](dynamic-f03ad76/report.md) · [覆盖规划基线](refactor-baseline-20261113/experiments/comparison.md) · [导航插件对照](coverage-direct-20261116/strict-ab/ab-report.md)

## 从场景找数据

整图清扫按 Gazebo 真值验收，覆盖率分母为可清扫内区，排除墙边和家具边缘留给沿边清扫的区域。分区任务按清扫节点的覆盖率验收。两者都要求 Action 成功、场景检查通过、测量有效且未超时。**覆盖目标为 90%，路径效率 80% 是可选的额外门槛。**

| 场景 | 版本与范围 | 验收结果 | 重点观察 |
|---|---|---|---|
| [正式客厅](gap-recovery-7a194fd/living/summary.csv) | `7a194fd` 整图 | 3/3，真值均值 92.41% | 最慢 736.3 s。第二轮启动重试一次，尚未下发清扫任务 |
| [双房间](gap-recovery-7a194fd/double-010/summary.csv) | `7a194fd` 整图 | 3/3，真值均值 90.34% | 三轮都验证了暂停与恢复，最低真值 90.29% |
| [障碍岛](gap-recovery-7a194fd/islands/summary.csv) | `7a194fd` 整图 | 1/1，真值 90.82% | 单轮路径效率 88.86%，重复行驶率 9.09% |
| [窄通道](gap-recovery-7a194fd/narrow/summary.csv) | `7a194fd` 整图 | 1/1，真值 91.77% | 路径效率 58.33%，重复行驶率 35.85% |
| [动态障碍](dynamic-f03ad76/report.md) | `f03ad76` 分区 | 1/1，任务覆盖率 91.19% | 两次碰撞后均从原索引继续。一次恢复结束时仍有接触 |

[`7a194fd` 五场景完整记录](gap-recovery-7a194fd/report.md)包括 8 轮整图和 1 轮分区任务，共 9 轮通过。另有 3 轮余量探索，未计入正式验收。表中最后一行为碰撞恢复修复后的独立复测，保留[原分区记录](gap-recovery-7a194fd/dynamic/summary.csv)供核对。

### 首页三图的轨迹来源

[轨迹图](../docs/assets/core-traces.png)使用 [2026 年 11 月 21 日复测](sim-rerun-20261121-152814/report.md)的单轮存档。每个目录中的 `pose-comparison.csv` 提供 `truth_x`、`truth_y`，`coverage-grids.json` 提供真值网格。下列格数可用于核对图和该轮原始结果，不能当作后续版本的多轮均值。

| 存档目录 | 已覆盖格 / 验收格 | 真值覆盖率 |
|---|---:|---:|
| [正式客厅](sim-rerun-20261121-152814/living_room/living_room/run-1/) | 5,043 / 5,450 | 92.53% |
| [双房间](sim-rerun-20261121-152814/multi_room/multi_room/run-1/) | 1,609 / 1,750 | 91.94% |
| [障碍岛](sim-rerun-20261121-152814/islands/islands/run-1/) | 1,419 / 1,568 | 90.50% |

## 故障复现与修复验证

| 问题 | 现场证据与后续验证 |
|---|---|
| 碰撞恢复会跳过下一点吗？ | [旧仿真日志](sim-rerun-20261121-152814/dynamic/dynamic/run-1/launch.log#L457)出现 `RECOVERING → RECOVERING` 非法转换。[修复与复测](dynamic-f03ad76/report.md)分别记录 Gazebo 中的导航中断和受控测试中的迟到碰撞。 |
| 客厅为何超时？ | [初次五场景验收](regression-adffdde/report.md)中客厅在 900 s 时被取消，真值 89.82%。[补扫重规划与覆盖余量实测](gap-recovery-7a194fd/report.md)记录了遇阻时重规划和保留末轮可达目标的处理。两批运行负载不同，不能直接计算提速比例。 |
| 为何定位丢失后一直停车？ | [窄通道超时记录](sim-rerun-20261121-152814/report.md#窄通道)显示真值到 33.47% 后任务暂停。[静止定位更新与补扫复测](narrow-recovery-20261126/report.md)记录了 AMCL 静止更新、定位稳定窗口和补扫上限对照。四轮上限下三次常规运行均达标，真值均值 91.66%，效率均值 58.39%。 |
| 定位恢复会覆盖人工暂停吗？ | [定位故障注入记录](geometry-localization-events-20261115/verification-summary.yaml)显示丢失定位后 4 s 内覆盖率和里程保持不变，定位恢复后人工暂停仍生效。 |
| Action 成功与真值达标是否一致？ | [双房间首轮](regression-adffdde/report.md)任务估算 90.80%，真值只有 88.91%。[稳定版本复测](stable-20261121/report.md)中窄通道真值达到 91.17%，任务估算 89.84%，Action 仍失败。两个指标需要分别检查。 |

## 覆盖规划和导航插件分别带来什么变化？

### 覆盖策略与弓字形基线

[实验设计](../docs/refactor_and_baseline.md) · [重构与验收报告](refactor-baseline-20261113/report.md) · [逐图对照](refactor-baseline-20261113/experiments/comparison.md) · [原始数值](refactor-baseline-20261113/experiments/comparison.json)

双房间、障碍岛、窄通道、L 形多房间、复杂家具各运行两种算法，每种一次。10 轮 Action 成功且真值覆盖率达到 90%。下表为五图算术均值，变化按未舍入数据计算。

| 指标 | 弓字形基线 | 优化覆盖策略 | 变化 |
|---|---:|---:|---:|
| 首次达到 90% 真值覆盖的里程 | 17.96 m | 14.49 m | 减少 19.3% |
| 最终真值里程 | 20.09 m | 15.55 m | 减少 22.6% |
| 路径效率 | 56.61% | 74.51% | 提高 17.90 个百分点 |
| 重复行驶率 | 39.55% | 25.63% | 降低 13.92 个百分点 |

L 形场景中，优化策略达到 90% 多走 0.75 m，最终多走 0.60 m。该批数据早于补扫 2-opt 和连续航点合批，无法单独衡量这两项改动的收益。

### Navfn 与主扫短直连

[执行路径分析](coverage-direct-20261116/report.md) · [坐标与时间对齐](coverage-direct-20261116/analysis/coordinate-alignment.md) · [严格 A/B 报告](coverage-direct-20261116/strict-ab/ab-report.md) · [统计表](coverage-direct-20261116/strict-ab/ab-summary.csv)

固定优化覆盖策略和控制器，A 组使用 Navfn，B 组只对主扫启用 `CoverageDirectPlanner`，补扫仍用 Navfn。障碍岛每组 2 轮，平均最终里程由 11.52 m 降至 11.05 m。窄通道每组 3 轮，任务成功数分别为 2 和 1。其余三图每组各一次。短直连未显示跨场景稳定收益，因此保留为可选插件。

## 历史跨地图测试

- [三张静态地图，各三轮](acceptance-2026-11-12/acceptance-report.md)中，双房间、障碍岛、窄通道真值达标次数依次为 2/3、3/3、1/3。
- [L 形多房间和复杂家具，各三轮](cross-map-20261113.ybb8Lk/report.md)沿用同一组参数，真值达标次数分别为 3/3 和 2/3。与前三图使用的源码、里程计、ToF 和重试配置不同，不能合并表述为同一版本五图各三轮。
- [整屋茶几通道调整](whole-house-wide-gap-2026-11-12/REPORT.md)记录了家具位置、真值覆盖率和里程。该轮达到 90% 时效率为 81.06%，任务终止时为 74.29%，说明统计截止点会影响效率。

## 原始数据归档

部分历史轨迹、规划器事件、运行日志、地图和源码快照已离线归档。
历史报告中的原始路径对应当时的实验目录。可通过仓库保留的汇总和 `result.json` 核对历史结论。

恢复单个原始文件时，将以下占位符换成实际路径。

```bash
cd "<项目目录>"
cp -a "<归档目录>/files/results/<实验目录>/<文件>" "results/<实验目录>/<文件>"
```

## 后续实验

`results/.gitignore` 默认忽略详细日志、地图、轨迹与新实验的其他生成文件，只放行报告和约定的指标文件名。
需要提交额外证据时，先确认内容和体积，再用 `git add -f <具体文件>`，或为明确的验收目录添加例外。
完整保留例外目前包括 `stable-20261121/` 和 `sim-rerun-20261121-152814/`。不要将临时构建结果或整个原始实验目录批量强制加入 Git。
