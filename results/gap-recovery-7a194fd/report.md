# 补扫重规划与覆盖余量实测

[版本 7a194fd](https://github.com/xubenshan/ros2_sweeper/commit/7a194fd7a8fd4c7a3632892405960dcca8cb2852) 在 Gazebo 串行完成五个场景的 **9 轮清扫，9 轮通过，无清扫超时**。客厅、双房间各连续运行 3 轮，另外三个场景各运行 1 轮。双房间每轮都验证了暂停和恢复。另有 3 轮余量对照和 1 次未进入清扫的启动重试，分别记录。

## 逐轮验收

每轮须满足 Action 成功、场景检查通过、测量有效、未触发 900 秒超时，并达到 90% 覆盖率。整图任务按 Gazebo 独立真值验收。动态障碍只清扫指定分区，按任务覆盖率验收，整图真值仅供参考。整图理想路径与分区里程的范围不同，表中省略分区效率。

本次没有启用 80% 路径效率硬性要求。客厅与双房间的平均效率分别为 74.95% 和 79.03%。[窄通道上次实测](../regression-adffdde/layouts/narrow/run-1/result.json)的路径效率为 65.69%，本轮降到 58.33%，重复行驶率由 29.90% 升到 35.85%。每个版本仅各有 1 个窄通道样本，无法据此确定变化原因。

动态障碍有 60 次障碍物位置更新和 1 次接触恢复。恢复动作结束时日志仍显示右侧接触（`contact=right`），随后任务完成。该次恢复的 `contact_recoveries_cleared` 为 0，验收结果只表示完成了分区清扫和相应场景检查。

| 场景与轮次 | 用时（秒） | 整图真值 | 任务覆盖率 | 里程（m） | 路径效率 | 重复行驶率 | 补扫轮数 | 接触恢复次数 | 通过 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---|
| [正式客厅 1](living/living_room/run-1/result.json) | 736.3 | 92.86% | 91.01% | 44.49 | 76.56% | 18.64% | 4 | 0 | 是 |
| [正式客厅 2](living/living_room/run-2/retry-1/result.json) | 670.9 | 92.66% | 91.03% | 45.13 | 75.47% | 20.05% | 3 | 1 | 是 |
| [正式客厅 3](living/living_room/run-3/result.json) | 671.5 | 91.71% | 90.28% | 46.77 | 72.83% | 23.64% | 4 | 1 | 是 |
| [双房间 1](double-010/multi_room/run-1/result.json) | 183.3 | 90.29% | 90.86% | 13.85 | 78.95% | 19.93% | 4 | 0 | 是 |
| [双房间 2](double-010/multi_room/run-2/result.json) | 151.3 | 90.34% | 90.91% | 13.65 | 80.14% | 20.31% | 4 | 0 | 是 |
| [双房间 3](double-010/multi_room/run-3/result.json) | 150.6 | 90.40% | 90.86% | 14.02 | 78.00% | 25.07% | 4 | 0 | 是 |
| [障碍岛](islands/islands/run-1/result.json) | 125.7 | 90.82% | 90.82% | 11.03 | 88.86% | 9.09% | 4 | 0 | 是 |
| [窄通道](narrow/narrow/run-1/result.json) | 188.2 | 91.77% | 90.90% | 16.14 | 58.33% | 35.85% | 4 | 0 | 是 |
| [动态障碍](dynamic/dynamic/run-1/result.json) | 116.9 | 45.80% | 91.62% | 5.93 | — | 12.74% | 3 | 1 | 是 |

## 客厅遇阻后的处理

[优化前的客厅记录](../regression-adffdde/living/living_room/run-1/result.json)在 900 秒时被脚本取消，真值覆盖率 89.82%。本次 3 轮清扫都在 737 秒以内完成，平均用时 692.9 秒，真值覆盖率均值 92.41%，平均行驶 45.46 m。上次记录的 42.57 m 对应尚未完成的任务。两次测试的并行负载和路线也不同，不能直接用 900 秒计算提速比例。

- 第 1 轮在补扫第 14 号航点无进展后结束该轮路线，重新规划了 6 个航点。
- 第 2 轮的[首次启动](living/living_room/run-2/result.json)发生 Nav2 `planner_server/change_state` 应答超时。脚本尚未下发清扫任务，按默认一次启动重试切换 ROS 域后完成清扫。表中用时从清扫任务启动算起，不含启动等待和重试。
- 第 3 轮在第 1 条补扫路线的第 22、23 号航点连续无进展。管理器放弃这两个点后，用最新覆盖网格和代价地图重新规划，生成 13 个航点。最后一轮仍尝试剩余可达点。最终任务覆盖率 90.28%，达到原目标，按补扫轮次上限结束。
- 第 2、3 轮各记录 1 次接触恢复，两次均已解除接触。碰撞预测和速度保护全程开启。

## 双房间覆盖余量对照

下表是 3 次独立试跑，每个余量只跑一次，均包含人工暂停与恢复，不计入正式验收。原始目标保持 90%。补扫规划和任务管理器共用 `coverage_completion_margin`，规划余量不影响独立真值验收线。

| 额外余量 | 整图真值 | 任务覆盖率 | 里程（m） | 路径效率 | 重复行驶率 | 补扫轮数 |
|---|---:|---:|---:|---:|---:|---:|
| [1 个百分点](margin-010/multi_room/run-1/result.json) | 90.63% | 91.03% | 14.99 | 72.96% | 31.89% | 3 |
| [2 个百分点](margin-020/multi_room/run-1/result.json) | 91.60% | 92.06% | 15.08 | 72.53% | 26.68% | 4 |
| [2.5 个百分点](margin-025/multi_room/run-1/result.json) | 91.94% | 92.51% | 13.98 | 78.25% | 19.83% | 3 |

按从小到大的顺序，先对 1 个百分点余量做连续 3 轮验证。三轮均通过，保留默认值 0.01。三轮都用满 4 轮补扫，最低真值只高于验收线 0.29 个百分点。单次试跑不能证明某一余量在里程或效率上占优。

[优化前的双房间首轮](../regression-adffdde/layouts/multi_room/run-1/result.json)真值为 88.91%，[单独复测](../regression-adffdde/solo/multi_room/run-1/result.json)为 90.69%。本次正式验收平均真值 90.34%，平均行驶 13.84 m。仍需更多样本评估定位偏差和清扫路线变化带来的波动。

## 复测命令

在项目根目录按 [README](../../README.md#2-编译与单元测试) 编译，使用 ROS 2 Jazzy、Gazebo Harmonic 和轮式里程计。以下 Bash 命令依次运行余量对照、双房间和客厅连续验收、其他场景验收。各批次输出到新目录。默认允许 Nav2 未就绪时重试启动一次，清扫任务启动后不重跑失败轮次。

```bash
out=$(mktemp -d "$PWD/results/gap-check.XXXXXX")
opts=(
  --no-gui --odom-source robot_wheels --no-direct-sweep-navigation --through-poses
  --compare-poses --collision-aware-nav --clearance-control --precise-gap-navigation
  --target-gap-coverage --gap-efficiency-target 0.8 --guard-gap-goals
  --open-floor --refine-sweep --timeout 900
)
for trial in 010:103 020:105 025:107; do
  margin=${trial%:*}
  scripts/run_cleaning_benchmark.sh "${opts[@]}" --domain "${trial#*:}" \
    --scenario multi_room --whole-map --exercise-pause \
    --coverage-completion-margin "0.$margin" --output "$out/margin-$margin"
done
scripts/run_cleaning_benchmark.sh "${opts[@]}" --domain 109 --scenario multi_room \
  --whole-map --exercise-pause --runs 3 --output "$out/double-010"
scripts/run_cleaning_benchmark.sh "${opts[@]}" --domain 116 --scenario living_room \
  --runs 3 --output "$out/living"
scripts/run_cleaning_benchmark.sh "${opts[@]}" --domain 122 --scenario islands \
  --whole-map --output "$out/islands"
scripts/run_cleaning_benchmark.sh "${opts[@]}" --domain 125 --scenario narrow \
  --whole-map --output "$out/narrow"
scripts/run_cleaning_benchmark.sh "${opts[@]}" --domain 128 --scenario dynamic \
  --output "$out/dynamic"
```
