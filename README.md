# ROS 2 自主清扫机器人

![ROS 2 Jazzy](https://img.shields.io/badge/ROS%202-Jazzy-22314E?logo=ros)
![Ubuntu 24.04](https://img.shields.io/badge/Ubuntu-24.04-E95420?logo=ubuntu&logoColor=white)
![C++17](https://img.shields.io/badge/C%2B%2B-17-00599C?logo=cplusplus)
![Nav2](https://img.shields.io/badge/Navigation-Nav2-0A66C2)
![Gazebo](https://img.shields.io/badge/Simulation-Gazebo-F58113)

基于 ROS 2 Jazzy、Nav2 和 Gazebo Harmonic 的室内清扫仿真系统。给定栅格地图和覆盖目标，机器人规划清扫带，执行连续航点，再根据实际走过的区域补扫。任务管理器处理暂停、碰撞恢复、换图和断点续扫。Gazebo 真值独立记录行驶轨迹和覆盖率，不参与导航决策。

[构建与运行](#构建与运行) · [系统架构](#系统架构) · [动态障碍回归](results/dynamic-f03ad76/report.md) · [实验索引](results/README.md)

## 三张地图上的整图清扫

**正式客厅、双房间、障碍岛的 7 轮整图清扫全部通过。** [这批验收](results/gap-recovery-7a194fd/report.md)使用版本 `7a194fd`，采用轮式里程计、Navfn 全局规划器和 RPP 控制器。每轮都要求清扫任务成功、测量有效、未超时，且 Gazebo 真值覆盖率达到 90%。多轮数据取算术平均，点击场景名可查每轮 CSV。

| 场景 | 验证内容 | 通过轮次 | 真值覆盖率 | 真值里程 | 清扫用时 | 路径效率 |
|---|---|---:|---:|---:|---:|---:|
| [正式客厅](results/gap-recovery-7a194fd/living/summary.csv) | 家具绕行、补扫重规划 | 3/3 | **92.41%** | 45.46 m | 692.9 s | 74.95% |
| [双房间](results/gap-recovery-7a194fd/double-010/summary.csv) | 跨门洞、人工暂停与恢复 | 3/3 | **90.34%** | 13.84 m | 161.7 s | 79.03% |
| [障碍岛](results/gap-recovery-7a194fd/islands/summary.csv) | 绕开三个独立障碍物 | 1/1 | **90.82%** | 11.03 m | 125.7 s | 88.86% |

客厅有一次 Nav2 启动重试，未下发清扫任务，表中用时不含启动等待。双房间三轮真值为 90.29%–90.40%，离验收线较近。障碍岛只有一次样本。路径效率单独统计，本批未启用 80% 效率门槛。

![正式客厅、双房间和障碍岛的 Gazebo 真值轨迹，绿色为已覆盖区域，橙色为漏扫区域](docs/assets/core-traces.png)

图为[2026 年 11 月 21 日存档的单轮轨迹](results/sim-rerun-20261121-152814/report.md)，用于观察家具间绕行、穿门和折返。上表来自后续的补扫优化验收。各图按版面独立缩放。

## 碰撞恢复与窄通道

- **动态障碍**　碰撞恢复修复后，`f03ad76` 在 Gazebo 完成一轮分区清扫，任务覆盖率 **91.19%**。两次碰撞后都从原航点索引继续，19 个航点全部完成。第一次脱困动作结束时仍有左侧接触。[回归记录与复测命令](results/dynamic-f03ad76/report.md)
- **窄通道**　[定位恢复专项](results/narrow-recovery-20261126/report.md)中，补扫上限为四轮时，三次常规运行均达到 90% 真值目标，平均路径效率为 58.39%。[后续单轮验收](results/gap-recovery-7a194fd/narrow/summary.csv)真值覆盖率为 91.77%，路径效率为 58.33%。重复穿越通道仍是主要开销之一。

## 覆盖规划与导航对照

[五图弓字形基线实验](results/refactor-baseline-20261113/experiments/comparison.md)比较了两种覆盖策略。每张图、每种策略各运行一次，10 轮均达到 90% 真值覆盖。优化策略的平均达标里程从 **17.96 m 降至 14.49 m**，平均最终里程从 **20.09 m 降至 15.55 m**，减少 **22.6%**。L 形多房间是反例，优化策略最终多走 0.60 m。

该实验早于补扫 2-opt 和连续航点合批。另一次 [Navfn 与短直连插件 A/B 实验](results/coverage-direct-20261116/strict-ab/ab-report.md)固定覆盖算法，只切换主扫全局规划器。短直连在部分地图缩短了局部路径，双房间和 L 形场景的最终里程却增加，因此默认保留 Navfn。

## 效果演示

![Gazebo、RViz2 与清扫覆盖演示](docs/assets/sweeper-demo.gif)

<details>
<summary>查看客厅仿真、RViz2 界面和覆盖率曲线</summary>

| 客厅仿真与机器人模型 | 清扫界面与覆盖率曲线 |
|---|---|
| ![正式客厅仿真](docs/assets/gazebo-living-room.png) | ![覆盖网格和清扫路线](docs/assets/cleaning-rviz-clean.png) |
| ![机器人模型](docs/assets/rviz-robot-model.png) | ![历史单轮客厅覆盖率与真值里程曲线](docs/assets/living-room-coverage.png) |

传入 `rviz:=true` 自动加载 [cleaning.rviz](ros2_ws/src/robot_sweeper_bringup/rviz/cleaning.rviz)。默认显示地图、机器人、覆盖网格、路线与目标位姿，可按需展开 TF、激光、AMCL 粒子、代价地图和真值图层。

</details>

## 系统架构

![清扫任务、覆盖规划、Nav2、运动仲裁和独立验收的关系](docs/assets/system-architecture.drawio.svg)

| 模块 | 主要职责 |
|---|---|
| [清扫接口](ros2_ws/src/robot_cleaning_interfaces/action/CleanTask.action) | `CleanTask` Action 接收整图或分区目标，反馈状态和航点进度，返回完成数、失败数、覆盖率与里程。 |
| [覆盖规划](ros2_ws/src/robot_coverage_planner/src/coverage_plan.cpp) | 从 `OccupancyGrid` 计算可达区域，搜索清扫带方向与相位。补扫时用 Wavefront 距离和 2-opt、relocate 重排目标，模拟沿途覆盖并跳过已扫目标。 |
| [任务管理](ros2_ws/src/robot_cleaning_manager/src/cleaning_task_manager.cpp) | 管理状态转换、碰撞恢复和检查点。任务代次与导航序号隔离迟到回调，地图版本不一致时阻止启动或撤销运动授权。 |
| [导航执行](ros2_ws/src/robot_cleaning_manager/src/navigation_executor.cpp) | [按转角、距离与代价地图合批](ros2_ws/src/robot_cleaning_manager/src/waypoint_batcher.cpp)，平滑段交给 `NavigateThroughPoses`，急弯或批次失败时切换到 `NavigateToPose`。 |
| [定位监控](ros2_ws/src/robot_cleaning_manager/src/localization_health_monitor.cpp) | 联合 AMCL 协方差、TF 与位姿新鲜度判断定位状态。丢失时暂停并冻结统计，停车后请求静止更新。定位恢复不会解除人工暂停或急停。 |
| [速度仲裁](ros2_ws/src/robot_motion_safety/src/cmd_vel_arbiter.cpp) | 仲裁导航、沿边、遥控和恢复指令。取消导航时先撤销运动授权，清空旧指令并输出零速度，再等待 Nav2 确认。 |
| [仿真与评估](ros2_ws/src/robot_sweeper_bringup/launch/sweeper.launch.py) | 从 [OOMWOO 模型和仿真工具](ros2_ws/src/oomwoo_ws/)加载几何配置，启动 Gazebo、Nav2、清扫节点和[独立真值评估器](ros2_ws/src/oomwoo_ws/oomwoo-ros2-tools/src/oomwoo_sim_support/oomwoo_sim_support/coverage_meter_node.py)。 |

[导航调用边界](docs/coverage-nav2-architecture.md) · [任务状态机、参数与基线设计](docs/refactor_and_baseline.md) · [历史实验与失败样本](results/README.md)

<details>
<summary>查看任务中断、进度保存与导航回退策略</summary>

- **任务恢复**　[检查点](ros2_ws/src/robot_cleaning_manager/src/checkpoint_store.cpp)通过临时文件和原子重命名保存进度。续扫时核对地图内容、几何参数和坐标系。定位健康消息中断 1 秒触发暂停，连续收到 2 秒健康消息后，只有因定位暂停的任务可自动恢复。
- **进度一致性**　导航执行器根据 `number_of_poses_remaining` 提交已通过的航点。碰撞时记录当时已接受的导航目标范围，取消完成后仅对仍未完成的目标执行失败处理。两次导航之间收到碰撞消息时保留脱困动作，下一航点不会被记为失败。
- **规划与执行**　覆盖规划服务和高频采样使用不同的回调组。默认全局规划器为 Navfn，控制器为 RPP。开启 `direct_sweep_navigation:=true` 可在主扫中试用 [CoverageDirectPlanner](ros2_ws/src/robot_coverage_planner/src/coverage_direct_planner.cpp)，代价地图或机器人轮廓检查不通过时回退到 Navfn。
- **事件查询**　通过 `CleaningEvent` 和 [ListCleaningEvents](ros2_ws/src/robot_cleaning_interfaces/srv/ListCleaningEvents.srv)追踪任务状态转换、航点放弃与恢复原因。

</details>

## 自动化测试

[GitHub Actions](.github/workflows/ci.yml) 在推送和 Pull Request 时调用 `scripts/run_ci.sh`，在 `log/ci/` 独立编译并运行核心包、[Benchmark 判定测试](scripts/test_benchmark.py)和无 Gazebo 的 ROS 2 故障注入。Gazebo 场景单独运行。

在 `f03ad76` 上本地复测，5 个核心包的 `colcon test-result` 共汇总 103 项（88 个用例和 15 个 CTest 套件入口），无错误、失败或跳过。另有 23 个 Benchmark 判定用例和 14 个补扫与碰撞用例全部通过。

| 测试入口 | 检查内容 |
|---|---|
| [补扫与碰撞](scripts/verify_gap_completion.py) | 无可达补扫点的完成判定、连续失败重规划、碰撞取消后重试原目标、航点间和末点后迟到的碰撞消息。 |
| [取消与失联](scripts/verify_cancel_timeout.py) | 模拟 Nav2 拒绝取消并持续发送非零速度，要求仲裁器在 200 ms 内输出零速度并保持停车。该阈值衡量软件指令响应。 |
| [地图同步](scripts/verify_map_startup.py) | 延迟到图、同尺寸地图内容不一致、旧请求、运行中仅规划器换图。 |
| [急停与定位](scripts/verify_estop.py) · [运动仲裁](scripts/verify_motion_safety.py) | 急停锁存、心跳超时、控制源切换、定位失联和自动恢复条件。 |
| [动态阻塞重规划](scripts/verify_coverage_replan.py) | 主扫遇阻、临时跳过障碍、补扫中局部代价地图变化。 |

## 构建与运行

### 1. 环境要求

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

### 2. 编译与单元测试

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

直接调用覆盖服务的客户端需与工作区一起重新编译。先订阅 `/cleaning/planner_map_id`（`std_msgs/String`，Reliable + Transient Local），确认版本与任务地图一致，再把非空 `map_id` 传给 `BeginCoverage` 和 `PlanCoverage`。两项服务的响应和 `CoverageStatus` 都携带该字段。使用 `CleanTask` 的客户端无需新增参数，旧检查点仍可用。

### 3. 启动仿真与执行清扫任务

在第一个终端启动 Gazebo、AMCL、Nav2、清扫应用、真值评估器与 RViz2。

```bash
source /opt/ros/jazzy/setup.bash
source install/setup.bash

ros2 launch robot_sweeper_bringup sweeper.launch.py \
  implementation:=cpp \
  mode:=localize \
  gui:=true \
  rviz:=true \
  evaluate:=true \
  open_floor:=true
```

等待 Nav2 就绪，在第二个终端下发整屋清扫任务。

```bash
source /opt/ros/jazzy/setup.bash
source install/setup.bash

ros2 action send_goal --feedback \
  /cleaning/task \
  robot_cleaning_interfaces/action/CleanTask \
  "{task_id: 'living-room-demo', mode: 0, regions: [], target_coverage: 0.90, resume_checkpoint: false}"
```

在加载相同环境的终端中任选一条命令，查看状态或真值指标。

```bash
ros2 topic echo /cleaning/state
ros2 topic echo /cleaning/progress
ros2 topic echo /coverage_meter/ratio
ros2 topic echo /coverage_meter/efficiency
```

### 4. 自动化 Benchmark 回归

在仓库根目录运行下方命令，以 90% 为目标验收四个整图场景和一个动态障碍分区场景。双房间额外验证人工暂停和恢复。只复测三张展示地图时，可使用[分场景命令](results/gap-recovery-7a194fd/report.md#复测命令)中的 `living_room`、`multi_room`、`islands` 三条命令。单独验证碰撞恢复见[动态障碍复测](results/dynamic-f03ad76/report.md#复测方法)。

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

### 5. Gazebo 断点续扫验证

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
