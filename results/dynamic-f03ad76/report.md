# 动态障碍分区清扫与碰撞恢复

2026 年 12 月 27 日，在 [`f03ad76`](https://github.com/xubenshan/ros2_sweeper/commit/f03ad7605e77f4bb8fc10e3fa3c659d79ec8d924) 上运行一次 Gazebo 动态障碍任务。**分区覆盖率 91.19%，通过 90% 验收。** 两次碰撞均发生在导航目标执行期间，恢复后都从被中断的索引继续。航点成功后才收到碰撞消息的情况由下方受控测试单独验证。

[单轮原始结果](dynamic/run-1/result.json) · [实际下发的导航目标](dynamic/run-1/navigation-goals.csv) · [逐轮 CSV](summary.csv) · [汇总 JSON](summary.json)

## 本轮结果

| 检查项 | 观测值 |
|---|---|
| 清扫范围 | `west`、`east` 两个指定分区，目标 90%，规划余量 1 个百分点 |
| 任务状态 | `SUCCEEDED`，测量有效，未超时，脚本退出码 0 |
| 启动与清扫 | 首次启动就绪用时 23.6 s，清扫用时 116.0 s，清扫仿真时间 109.7 s |
| 行驶里程 | Gazebo 真值 6.95 m，任务估算 6.62 m |
| 动态障碍 | Gazebo 确认 62 次障碍物位置更新 |
| 航点 | 主扫 18 个、补扫 1 个，完成 19 个，失败 0 个 |
| Nav2 目标 | 成功 10 次，取消 2 次，失败 0 次。一个合批目标可包含多个航点 |
| 碰撞恢复 | 启动和完成各 2 次，动作结束时 1 次仍有接触、1 次确认已解除 |

[验收脚本](../../scripts/run_cleaning_benchmark.py)按任务反馈的 `task_coverage` 判定分区清扫。评估器的 `ratio` 为 **50.69%**，分母是整图可清扫区域。分区没有独立真值验收，整图理想里程和本轮分区里程也不可直接比较。因此 `regression_passed=true`，`truth_coverage_passed` 和 `efficiency_passed` 均为空，`performance_passed=false`。汇总中的 `efficiency=1.0` 不代表分区路径效率。

## 碰撞发生后执行了哪个航点

[导航记录](dynamic/run-1/navigation-goals.csv)中的 `sequence` 为下发序号，`index` 为从 0 开始的路线索引。合批时该索引指向批次起点，坐标字段记录批次终点。

| 事件 | 碰撞时 | 恢复后的第一条指令 | 结果 |
|---|---|---|---|
| 第一次，左侧接触 | 序号 5，从索引 5 开始，合批 2 点 | 序号 6，索引仍为 5，调整位置后单点执行 | 随后发送索引 6。恢复动作结束时仍报告 `contact=left` |
| 第二次，左侧接触 | 序号 10，索引 14，单点执行 | 序号 11，从索引 14 重试，合批 4 点 | 主扫完成 18 点，进入补扫。恢复动作结束时报告 `contact=clear` |

下列内容摘自该轮 `launch.log` 的任务管理器输出，省略进程名、级别和时间戳。完整日志中没有 `Illegal task transition`。第二次恢复时的 `navigation failed` 触发了一次重试，重试成功，任务没有放弃该航点。

```text
Collision on left, next=5 interrupted_goals=2
Recovery complete, contact=left
Batch navigation failed (navigation failed); retrying waypoint 5 individually
Collision on left, next=14 interrupted_goals=1
Recovery complete, contact=clear
waypoint 14: navigation failed
task=dynamic-128-1798339415 state=SUCCEEDED completed=19 next=1/1
```

## 迟到碰撞的受控回归

同一构建运行了 [verify_gap_completion.py](../../scripts/verify_gap_completion.py)，14 个用例全部通过。其 `contact-recovery` 用例使用模拟 Nav2，依次验证主扫碰撞取消后重试原点、补扫首点成功后收到碰撞、末点成功后收到碰撞。补扫目标按 `0.2 → 0.3 → 0.4 m` 顺序下发，共完成 4 个航点，失败 0 个，未记录非法状态转换。

这一用例控制消息顺序。Gazebo 的单次成功只能说明本次动态场景完成，不能据此推断每次碰撞都会解除接触或所有时序均已覆盖。

## 复测方法

在 Ubuntu 24.04、ROS 2 Jazzy、Gazebo Harmonic 中按[构建步骤](../../docs/usage.md#编译与单元测试)编译。从仓库根目录使用 Bash 运行，输出写入新目录。参数沿用[上一批动态分区验收](../gap-recovery-7a194fd/report.md#复测命令)，不传 `--whole-map`。

```bash
source /opt/ros/jazzy/setup.bash
source install/setup.bash
out=$(mktemp -d "$PWD/log/dynamic.XXXXXX")
scripts/run_cleaning_benchmark.sh --scenario dynamic --runs 1 --domain 128 \
  --no-gui --odom-source robot_wheels --no-direct-sweep-navigation --through-poses \
  --compare-poses --collision-aware-nav --clearance-control --precise-gap-navigation \
  --target-gap-coverage --gap-efficiency-target 0.8 --guard-gap-goals \
  --open-floor --refine-sweep --timeout 900 --output "$out"

ROS_DOMAIN_ID=126 ROS_AUTOMATIC_DISCOVERY_RANGE=LOCALHOST python3 scripts/verify_gap_completion.py
```

每轮的 `result.json`、`launch.log` 和 `navigation-goals.csv` 位于 `$out/dynamic/run-1/`。如果 Nav2 在首次启动时未就绪，脚本默认允许一次启动重试，重试记录在 `retry-1/`。清扫任务启动后不会自动重跑。
