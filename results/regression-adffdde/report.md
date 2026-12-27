# Gazebo 五场景清扫验收与双房间复测

版本 `adffdde` 的首轮五个场景均取得有效测量，4 个清扫 Action 成功，**3 个场景通过验收**。双房间的整图真值未达标，正式客厅超时。每个场景首轮只运行一次，复测数据单列。

## 首轮实测

使用 ROS 2 Jazzy、Gazebo Harmonic、轮式里程计、优化覆盖规划器、Navfn 和 RPP，开启 `NavigateThroughPoses` 合批。运行前 `scripts` 和 `ros2_ws/src` 均无未提交修改。每轮要求 Action 成功、对应场景检查通过、测量有效、未超时且覆盖率至少达到 90%。

| 场景 | 范围 | Action | Gazebo 整图真值 | 任务覆盖率 | 路径效率 | 重复行驶率 | 真值里程 | Nav2 重规划次数 | 验收 |
|---|---|---|---:|---:|---:|---:|---:|---:|---|
| [双房间](layouts/multi_room/run-1/result.json) | 整图 | 成功 | 88.91% | 90.80% | 78.69% | 27.13% | 13.90 m | 15 | 未通过 |
| [障碍岛](layouts/islands/run-1/result.json) | 整图 | 成功 | 91.65% | 91.01% | 93.69% | 4.80% | 10.46 m | 15 | 通过 |
| [窄通道](layouts/narrow/run-1/result.json) | 整图 | 成功 | 91.30% | 90.77% | 65.69% | 29.90% | 14.33 m | 17 | 通过 |
| [正式客厅](living/living_room/run-1/result.json) | 整图 | 超时取消 | 89.82% | 88.53% | 80.02% | 20.08% | 42.57 m | 117 | 未通过 |
| [动态障碍](dynamic/dynamic/run-1/result.json) | 分区 | 成功 | 47.93% | 91.73% | — | 13.52% | 7.45 m | 58 | 通过 |

- **双房间**完成暂停、恢复和 4 轮补扫。任务上报 90.80%，独立真值只有 88.91%。在 1,750 个目标栅格中，64 格仅位姿估算判为已扫，31 格仅真值判为已扫。两者净差 33 格，约为 1.89 个百分点。整图验收按真值判定，静态场景组返回退出码 1。
- **正式客厅**在补扫期间达到 900 秒运行上限，脚本请求取消，Action 返回 `CANCELED`。本轮仿真时间 648.87 秒，实时率约 0.72，有 5 个 Nav2 目标失败、3 次进入恢复状态。脚本返回退出码 1。
- **动态障碍**完成 59 次障碍物位置更新和 1 次碰撞恢复。分区任务按任务覆盖率验收，当前评估器只提供整图真值，不能独立核验分区覆盖率。整图理想路径长度与分区行驶里程口径不同，表中省略这一行的路径效率。

## 双房间单独复测

[单独复测](solo/multi_room/run-1/result.json)沿用相同清扫参数、人工暂停和恢复步骤。任务覆盖率 90.86%，整图真值 **90.69%**，实际行驶 14.24 m，路径效率 76.83%，通过默认验收。任务估算与真值相差 3 格。

两轮的仿真实时率均约为 1.00。仅凭这两轮无法确定并行负载是否影响覆盖率，也无法证明双房间能稳定达标。复测不替换首轮记录。

## 如何复测

使用 [adffdde](https://github.com/xubenshan/ros2_sweeper/commit/adffdde366598ca66f6315d699b4fae57121cfa9) 的源码，按[构建步骤](../../docs/usage.md#编译与单元测试)编译，在仓库根目录使用 Bash 运行。以下命令另建输出目录，以免覆盖原始数据。每条命令独立验收，有一轮未通过就返回 1。

```bash
out=$(mktemp -d "$PWD/results/recheck.XXXXXX")
opts=(
  --no-gui --odom-source robot_wheels --no-direct-sweep-navigation --through-poses
  --compare-poses --collision-aware-nav --clearance-control --precise-gap-navigation
  --target-gap-coverage --gap-efficiency-target 0.8 --guard-gap-goals
  --open-floor --refine-sweep --timeout 900
)
scripts/run_cleaning_benchmark.sh --domain 66 --scenario living_room \
  "${opts[@]}" --output "$out/living"
scripts/run_cleaning_benchmark.sh --domain 73 --scenario layouts --exercise-pause \
  "${opts[@]}" --output "$out/layouts"
scripts/run_cleaning_benchmark.sh --domain 81 --scenario dynamic \
  "${opts[@]}" --output "$out/dynamic"
scripts/run_cleaning_benchmark.sh --domain 86 --scenario multi_room --whole-map --exercise-pause \
  "${opts[@]}" --output "$out/solo"
```

首轮客厅仿真与另外两组有时间重叠。三张静态地图按顺序运行，之后运行动态障碍。各场景使用不同的 ROS 域和 Gazebo 分区。双房间复测在其他场景结束后单独运行。上述命令逐条执行时为串行复测，仿真实时率、定位误差和路径选择可能随运行环境变化。

每个场景的 `result.json` 记录启动参数和测量值。汇总表中的 `regression_passed` 表示默认验收结论。整图路径效率达到 80% 是可选性能要求，本次未启用 `--require-performance`，每个场景的样本量也不足以评估性能稳定性。

| 批次 | 逐轮指标 | 通过次数与统计 |
|---|---|---|
| 双房间、障碍岛、窄通道 | [CSV](layouts/summary.csv) | [JSON](layouts/summary.json) |
| 正式客厅 | [CSV](living/summary.csv) | [JSON](living/summary.json) |
| 动态障碍 | [CSV](dynamic/summary.csv) | [JSON](dynamic/summary.json) |
| 双房间单独复测 | [CSV](solo/summary.csv) | [JSON](solo/summary.json) |
