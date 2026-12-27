# 构建、运行与测试

[启动清扫](../README.md#快速启动) · [自动化测试](#自动化测试) · [场景回归](#场景回归) · [断点续扫](#断点续扫)

## 安装依赖

- Ubuntu 24.04 + ROS 2 Jazzy Desktop
- Nav2、SLAM Toolbox、Gazebo Harmonic 与 `ros_gz`
- C++17、Python 3、CMake、colcon、GTest

```bash
git clone https://github.com/xubenshan/ros2_sweeper.git
cd ros2_sweeper

sudo apt update
sudo apt install -y python3-rosdep python3-colcon-common-extensions
source /opt/ros/jazzy/setup.bash
rosdep update
rosdep install --from-paths ros2_ws/src --ignore-src -r -y
```

## 编译与单元测试

```bash
source /opt/ros/jazzy/setup.bash
colcon build --symlink-install --parallel-workers 3 \
  --packages-up-to robot_sweeper_bringup oomwoo_gazebo oomwoo_sim_support
source install/setup.bash

colcon test --packages-select \
  robot_cleaning_interfaces robot_cleaning_manager \
  robot_coverage_planner robot_motion_safety robot_sweeper_bringup
colcon test-result --test-result-base build --all --verbose
```

## 启动与观测

按[快速启动](../README.md#快速启动)打开仿真并发送 [`CleanTask` 目标](../ros2_ws/src/robot_cleaning_interfaces/action/CleanTask.action)。默认使用客厅地图和 AMCL 定位。`rviz:=true` 加载 [cleaning.rviz](../ros2_ws/src/robot_sweeper_bringup/rviz/cleaning.rviz)，`evaluate:=true` 开启 Gazebo 独立真值评估。

| 客厅仿真与机器人模型 | 清扫界面与覆盖率曲线 |
|---|---|
| ![正式客厅仿真](assets/gazebo-living-room.png) | ![覆盖网格和清扫路线](assets/cleaning-rviz-clean.png) |
| ![机器人模型](assets/rviz-robot-model.png) | ![历史单轮客厅覆盖率与真值里程曲线](assets/living-room-coverage.png) |

在新终端中加载工作区，再任选一个话题查看任务状态或真值指标。

```bash
source install/setup.bash
ros2 topic echo /cleaning/state
ros2 topic echo /cleaning/progress
ros2 topic echo /coverage_meter/ratio
ros2 topic echo /coverage_meter/efficiency
```

### 接口与任务恢复

直接调用覆盖服务的客户端需与工作区一起重新编译。先订阅 `/cleaning/planner_map_id`（`std_msgs/String`，Reliable + Transient Local），确认版本与任务地图一致，再把非空 `map_id` 传给 `BeginCoverage` 和 `PlanCoverage`。两项服务的响应和 `CoverageStatus` 都携带该字段。使用 `CleanTask` 的客户端无需新增参数，旧检查点仍可用。

- **任务恢复**　[检查点](../ros2_ws/src/robot_cleaning_manager/src/checkpoint_store.cpp)通过临时文件和原子重命名保存进度。续扫时核对地图内容、几何参数和坐标系。定位健康消息中断 1 秒触发暂停，连续收到 2 秒健康消息后，只有因定位暂停的任务可自动恢复。
- **进度一致性**　导航执行器根据 `number_of_poses_remaining` 提交已通过的航点。碰撞时记录当时已接受的导航目标范围，取消完成后仅对仍未完成的目标执行失败处理。两次导航之间收到碰撞消息时保留脱困动作，下一航点不会被记为失败。
- **规划与执行**　覆盖规划服务和高频采样使用不同的回调组。默认全局规划器为 Navfn，控制器为 RPP。开启 `direct_sweep_navigation:=true` 可在主扫中试用 [CoverageDirectPlanner](../ros2_ws/src/robot_coverage_planner/src/coverage_direct_planner.cpp)，代价地图或机器人轮廓检查不通过时回退到 Navfn。
- **事件查询**　通过 `CleaningEvent` 和 [ListCleaningEvents](../ros2_ws/src/robot_cleaning_interfaces/srv/ListCleaningEvents.srv)追踪任务状态转换、航点放弃与恢复原因。

[系统架构图](assets/system-architecture.drawio.svg) · [Nav2 调用流程](coverage-nav2-architecture.md) · [任务状态机与参数](refactor_and_baseline.md)

## 自动化测试

[GitHub Actions](../.github/workflows/ci.yml) 在推送和 Pull Request 时调用 `scripts/run_ci.sh`，在 `log/ci/` 独立编译并运行核心包、[Benchmark 判定测试](../scripts/test_benchmark.py)和无 Gazebo 的 ROS 2 故障注入。Gazebo 场景单独运行。

在 `f03ad76` 上本地复测，5 个核心包的 `colcon test-result` 共汇总 103 项（88 个用例和 15 个 CTest 套件入口），无错误、失败或跳过。另有 23 个 Benchmark 判定用例和 14 个补扫与碰撞用例全部通过。

| 测试入口 | 检查内容 |
|---|---|
| [补扫与碰撞](../scripts/verify_gap_completion.py) | 无可达补扫点的完成判定、连续失败重规划、碰撞取消后重试原目标、航点间和末点后迟到的碰撞消息。 |
| [取消与失联](../scripts/verify_cancel_timeout.py) | 模拟 Nav2 拒绝取消并持续发送非零速度，要求仲裁器在 200 ms 内输出零速度并保持停车。该阈值衡量软件指令响应。 |
| [地图同步](../scripts/verify_map_startup.py) | 延迟到图、同尺寸地图内容不一致、旧请求、运行中仅规划器换图。 |
| [急停与定位](../scripts/verify_estop.py) · [运动仲裁](../scripts/verify_motion_safety.py) | 急停锁存、心跳超时、控制源切换、定位失联和自动恢复条件。 |
| [动态阻塞重规划](../scripts/verify_coverage_replan.py) | 主扫遇阻、临时跳过障碍、补扫中局部代价地图变化。 |

## 场景回归

在仓库根目录运行下方命令，以 90% 为目标验收四个整图场景和一个动态障碍分区场景。双房间额外验证人工暂停和恢复。只复测三张展示地图时，可使用[分场景命令](../results/gap-recovery-7a194fd/report.md#复测命令)中的 `living_room`、`multi_room`、`islands` 三条命令。单独验证碰撞恢复见[动态障碍复测](../results/dynamic-f03ad76/report.md#复测方法)。

```bash
out=$(mktemp -d "$PWD/log/benchmark.XXXXXX")
scripts/run_cleaning_benchmark.sh --scenario all --exercise-pause \
  --no-gui --odom-source robot_wheels --no-direct-sweep-navigation --through-poses \
  --compare-poses --collision-aware-nav --clearance-control --precise-gap-navigation \
  --target-gap-coverage --gap-efficiency-target 0.8 --guard-gap-goals \
  --open-floor --refine-sweep --timeout 900 --output "$out"
```

- `--scenario all` 包含 `multi_room`、`dynamic`、`narrow`、`islands`、`living_room`。`--whole-map` 会将动态障碍也切为整图。单独运行生成的静态场景时，加 `--whole-map` 执行整图任务。
- 默认要求每轮 Action 成功、场景检查通过、测量有效、未超时且覆盖率达到 `--target`。整图采用 Gazebo 独立真值。分区采用任务覆盖率，整图真值仅供参考。任一轮未通过，进程退出码为 1。
- 补扫默认在 15 秒无进展后取消当前导航（`--gap-progress-timeout`），单点失败后不原地重试（`--gap-retries 0`）。连续放弃两个航点后，若仍有补扫轮次，使用最新覆盖网格和代价地图重新规划。`--gap-failure-replan-threshold 0` 可关闭这一提前重规划策略。
- `--coverage-completion-margin` 可设为 0 至 0.10，默认为 0.01。管理器和两种补扫规划算法共用这一余量。按默认设置，任务达到 90% 后会在条件允许时继续补扫至 91%。无可达航点或轮次耗尽时按原始目标判定，验收线始终由 `--target` 指定。
- `--require-performance` 额外要求每轮路径效率达到 80%，仅适用于全部为整图且 `--runs` 至少为 3 的测试。`--startup-only` 只验证启动。
- 每轮 `result.json` 记录源码提交、工作区改动标记、启动参数和各项判定。`summary.csv` 列出逐轮结果，`summary.json` 按场景统计通过次数和有效测量值。

## 断点续扫

在仓库根目录执行。固定路线测试需要两个终端，脚本会自行启动并重启任务管理器，因此启动仿真时要设置 `task_manager:=false`。

```bash
# 终端 1
ROS_DOMAIN_ID=71 scripts/run_sweeper.sh implementation:=cpp task_manager:=false \
  benchmark_nav:=true gui:=false rviz:=false

# 终端 2，等待 Nav2 激活后执行
source install/setup.bash
ROS_DOMAIN_ID=71 ROS_AUTOMATIC_DISCOVERY_RANGE=LOCALHOST python3 scripts/verify_cleaning_action.py
```

控制权切换测试自行启动双房间仿真，依次验证导航、沿墙、遥控、看门狗停车和重启后的覆盖网格。日志及 `result.json` 写入指定目录。

```bash
source install/setup.bash
ROS_DOMAIN_ID=82 python3 scripts/verify_gazebo_handoff.py log/gazebo-handoff
```
