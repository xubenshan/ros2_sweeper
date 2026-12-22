# ROS 2 自主清扫机器人

![ROS 2 Jazzy](https://img.shields.io/badge/ROS%202-Jazzy-22314E?logo=ros)
![Ubuntu 24.04](https://img.shields.io/badge/Ubuntu-24.04-E95420?logo=ubuntu&logoColor=white)
![C++17](https://img.shields.io/badge/C%2B%2B-17-00599C?logo=cplusplus)
![Nav2](https://img.shields.io/badge/Navigation-Nav2-0A66C2)
![Gazebo](https://img.shields.io/badge/Simulation-Gazebo-F58113)

> 基于 ROS 2 Jazzy、Nav2 和 Gazebo Harmonic 构建的室内自主清扫机器人软件系统（C++17）。覆盖完整工程链路：覆盖路径规划与 2-opt 补扫优化、连续航点合批导航、长任务 Action 状态机与故障恢复、定位健康监控、运动安全仲裁、单一几何配置以及基于 Gazebo 真值的自动化回归验收。

## 效果演示

![Gazebo、RViz 与覆盖验收预览](docs/assets/sweeper-demo.gif)

演示涵盖 Gazebo 物理仿真、RViz2 定位与导航、实时覆盖网格更新、动态补扫以及独立真值评估。

### Gazebo 正式客厅仿真

![Gazebo 正式客厅仿真](docs/assets/gazebo-living-room.png)

仿真场景包含沙发、茶几、餐椅、电视柜等室内典型障碍，用于验证差速运动学、激光雷达/ToF 感知、碰撞恢复、家具绕行与动态障碍响应。

### RViz2 专用清扫界面

![RViz2 专用清扫界面：覆盖网格、任务路线与机器人位置](docs/assets/cleaning-rviz-clean.png)

项目提供专用 [`cleaning.rviz`](ros2_ws/src/robot_sweeper_bringup/rviz/cleaning.rviz) 视图（`rviz:=true` 时自动加载），默认聚焦栅格地图、机器人模型、运行时覆盖网格、规划路径、当前任务路线与目标位姿；TF、激光点、AMCL 粒子、代价地图与 Gazebo 真值覆盖图层默认折叠，排查问题时可按需展开。

| RViz2 机器人模型 | 整屋覆盖与真实轨迹 |
|---|---|
| ![RViz2 扫地机器人模型](docs/assets/rviz-robot-model.png) | ![正式客厅覆盖率和真实轨迹](docs/assets/living-room-coverage.png) |

左图用于检查 URDF、关节和 TF 树；右图基于 Gazebo 真值位姿绘制已覆盖区域、漏扫区域、实际行驶轨迹与覆盖率-里程曲线。

## 核心功能与工程亮点

1. **长任务 Action 编排与连续航点调度**（`robot_cleaning_manager`）
   - 基于 `CleanTask` Action 和类型安全 `TaskStateMachine` 管理 `WAITING_MAP`、`PLANNING`、`RUNNING`、`PAUSED`、`RECOVERING`、`STOPPING`、`CANCELING` 等全生命周期。
   - 通过 `WaypointBatcher` 按转向角、段长、点距与实时全局/局部代价地图将连续直线/缓弯航点合批，交由 Nav2 `NavigateThroughPoses` 连续跟踪；在急弯处单点切分，批次遇障时自动回退至单点 `NavigateToPose` + `WaypointGuard` 局部避让，并依托 `number_of_poses_remaining` 幂等提交中途进度。
   - 对任务与导航请求引入**代次（generation / sequence）校验**，隔离过期异步回调；支持暂停/恢复、取消、自定义 `SIGINT`/`SIGTERM` 优雅关机、Nav2 拒绝取消/失联兜底（`cancel_unconfirmed`），以及基于 `.tmp` + `rename` 原子落盘与地图哈希校验的检查点续扫。
   - 通过 `PauseOwnership` 明确划分定位异常暂停、人工暂停与急停的所有权边界。
   - 任务管理器和覆盖规划器按地图内容、几何参数和坐标系核对地图版本。版本一致后才初始化清扫，任一端在任务中换图都会先撤销运动授权，再等待 Nav2 取消导航。相同地图更新时间戳不影响续扫。
2. **覆盖路径规划与 2-opt 补扫优化**（`robot_coverage_planner`）
   - 基于 `OccupancyGrid`、机器人净空和清扫宽度生成多方向/相位/斜率候选清扫带，结合 Wavefront BFS 连通可达性、射线拉直与面向端点的 2-opt/relocate 顺序优化生成主清扫路线。
   - 运行时依据 TF 位姿持续更新覆盖网格，识别剩余漏扫区域并规划动态补扫；`optimize_gap_tour()` 基于真实 Wavefront 距离对补扫目标做 2-opt/relocate 重排，跳过沿途已顺带清扫的目标并在达标处提前截断。
   - 采用 `MultiThreadedExecutor` + 独立 `CallbackGroup` 隔离规划服务与高频覆盖采样。
   - 提供 `pluginlib` 实现的 `nav2_core::GlobalPlanner` 插件 `CoverageDirectPlanner`（可通过 `direct_sweep_navigation:=true` 启用，具备完整 costmap 锁与 footprint 碰撞校验及 Navfn 自动回退）。
3. **定位健康监控与静止恢复**（`localization_health_monitor`）
   - 结合 AMCL XY 协方差、TF 连通性与运动时数据新鲜度，通过迟滞阈值与稳定保持窗口判定 `HEALTHY` / `DEGRADED` / `LOST`。
   - 定位丢失时立即暂停导航、停止恢复动作、保存检查点并冻结覆盖率与里程统计；确认停车静止后限频请求 AMCL `request_nomotion_update`，待重新获得低协方差新鲜定位证据并通过稳定窗口后自动续扫。
   - 任务管理器和覆盖规划器分别使用单调时钟监测 10 Hz 的 `/cleaning/localization_health`。连续 1 秒未收到消息时暂停清扫、保存进度并冻结统计。断流后需连续收到 2 秒 `HEALTHY` 消息，只有因定位问题暂停的任务可以自动恢复。
4. **运动安全仲裁**（`robot_motion_safety`）
   - 集中仲裁导航（`/motion/nav`）、沿边、恢复和遥控速度输入，支持急停锁存、左右碰撞开关前向锁死、速度限幅以及主控心跳看门狗。
   - 清扫任务通过 `/cleaning/motion_enabled` 单独授权运动。Nav2 接受目标或开始碰撞恢复后才允许驱动。发起取消或检测到 Nav2 失活时立即撤销授权。Nav2 短暂失活时保留 5 秒恢复窗口，重新激活后只接受新的速度指令。
5. **单一几何真源与结构化可观测性**
   - `robot_geometry.yaml` 作为机器人半径、轮径、轮距、清扫半径和关键坐标系的唯一来源，由 Bringup 统一注入 Xacro、Gazebo、Nav2、清扫节点和真值评估器，并通过自动化测试校验一致性。
   - 通过 `Reliable + Transient Local` Topic 与 `ListCleaningEvents` 服务发布和检索结构化任务事件。
6. **独立真值验收与自动化回归**（`scripts/`、`oomwoo_ws`）
   - 使用 Gazebo 真值位姿独立计算覆盖率、实际里程、路径效率与重复行驶率，与运行时决策完全隔离。
   - 提供确定性简单弓字形 Baseline 对照，以及运动安全、取消竞态、动态阻塞重规划等自动化验证脚本。

## 系统架构

![ROS 2 自主清扫系统架构](docs/assets/system-architecture.drawio.svg)

```text
robot_geometry.yaml -> sweeper.launch.py
        -> Xacro / Gazebo + Nav2 Costmaps + 清扫节点 + 真值评估器

CleanTask Action -> CleaningTaskManager <-> Coverage Planner (Sweep + 2-opt Gap Tour)
                         ├── WaypointBatcher + NavigationExecutor
                         │       └── Nav2 (NavigateThroughPoses / NavigateToPose, Navfn + RPP)
                         │               -> Motion Safety -> Gazebo Robot
                         ├── CheckpointStore (原子检查点 + 地图哈希校验)
                         └── CleaningEvent (结构化事件日志与查询服务)

AMCL / TF / Odom -> LocalizationHealthMonitor
                         └── Manager 暂停/自动续扫 + Planner 冻结覆盖统计

Gazebo Ground Truth -> Coverage Meter -> 自动化回归与实验报告
```

### 导航执行策略

- **连续批次与单点混合执行**：连续平滑航点段通过 `NavigateThroughPoses` 行为树连续跟踪（`RemovePassedGoals` 半径贴合清扫宽度并在 `RateController(0.333 Hz)` 前实时更新进度）；急弯与回退目标通过 `NavigateToPose`（`IsPathValid` 按需重规划行为树）精确执行。
- **规划器与控制器**：默认全局规划器为 `GridBased`（`nav2_navfn_planner::NavfnPlanner`），控制器为 RPP `FollowPath`；传入 `direct_sweep_navigation:=true` 可在主清扫阶段切换至 `CoverageDirectPlanner` 插件。详细调用边界见 [`docs/coverage-nav2-architecture.md`](docs/coverage-nav2-architecture.md)。

## 仓库结构

```text
.
├── ros2_ws/
│   └── src/
│       ├── robot_cleaning_interfaces/   # CleanTask Action、定位健康与事件接口定义
│       ├── robot_cleaning_manager/      # 任务状态机、航点合批、Nav2 调度、定位监控与检查点
│       ├── robot_coverage_planner/      # 覆盖规划、2-opt 动态补扫、Baseline 与 Nav2 插件
│       ├── robot_motion_safety/         # 速度仲裁、急停、碰撞制动与心跳看门狗
│       ├── robot_sweeper_bringup/       # Gazebo、Nav2、清扫应用与 RViz2 一体化启动及测试
│       └── oomwoo_ws/                   # 扫地机器人模型、Gazebo 场景、基础工具与真值评估支持
├── scripts/                             # 场景生成、自动化回归、故障注入与轨迹分析脚本
├── docs/
│   ├── assets/                          # 架构图、演示 GIF 与仿真截图
│   ├── coverage-nav2-architecture.md    # Coverage Planner 与 Nav2 调用边界说明
│   └── refactor_and_baseline.md         # 任务管理器重构与 Baseline 实验设计
├── results/                             # 自动化测试报告、汇总指标与验收证据
└── README.md
```

## 验证与实测数据

### 1. 单元测试与故障注入

[GitHub Actions](.github/workflows/ci.yml) 在推送和 Pull Request 时运行格式检查、独立编译、核心包测试、Benchmark 判定测试与无 Gazebo 的 ROS 2 故障注入。在安装了工作流依赖的 Jazzy 环境中，运行 `scripts/run_ci.sh` 即可复现。构建目录位于 `log/ci/`，不覆盖日常工作区。完整 Gazebo 五场景验收单独运行。

- **核心 5 包单元测试**通过 `colcon test` 验证，结果为 **`103 tests, 0 errors, 0 failures, 0 skipped`**（88 项 GTest/Pytest 具体测试与 15 项 CTest 套件入口）。另有 [23 项 Benchmark 测试](scripts/test_benchmark.py)，覆盖参数传递、场景选择和验收判定。
- [**地图启动时序测试**](scripts/verify_map_startup.py)让任务管理器先收到地图，验证地图未到或同尺寸地图有一格不同时，任务保持 `WAITING_MAP`。同步后只初始化和规划一次。测试还覆盖空地图、超时、取消、急停、旧版本请求和运行中仅规划器换图。
- [**补扫结束测试**](scripts/verify_gap_completion.py)验证补扫规划成功但无可达航点时的任务结果。若有排除点，先移除排除点重试一次。仍无航点时，达到任务目标即可成功，无需额外达到默认的 1 个百分点余量。覆盖率不足、主扫路线为空或规划器报错时仍返回失败。
- **任务急停（[`verify_estop.py`](scripts/verify_estop.py)）**：等待地图或规划时触发急停，任务保持暂停。地图到达、路线返回、解除急停或定位恢复均不会自动启动导航。解除急停后，需等待在途规划完成，再调用 `/cleaning/resume` 手动恢复。
- **运动安全仲裁（`verify_motion_safety.py`）**：急停响应 **`1.23 ms`**，看门狗超时停车 **`0.311 s`**，源切换、碰撞制动、恢复暂停与心跳丢失停车全部通过。
- [**定位监控失联测试**](scripts/verify_estop.py)分别在任务运行中、人工暂停时和解除急停后中断健康消息，验证速度归零、覆盖冻结、检查点保存和恢复条件。单条健康消息无法恢复运动。
- [**取消拒收测试**](scripts/verify_cancel_timeout.py)模拟 Nav2 拒绝取消并持续发送非零速度。覆盖人工暂停、换图、导航超时、无进展、合批清扫达标和 Nav2 失活。要求仲裁器在 200 ms 内输出零速度，等待取消确认期间保持停车。另测短暂失活后的恢复和延迟到达的旧生命周期响应。
- [**动态阻塞重规划**](scripts/verify_coverage_replan.py)覆盖主扫遇阻、临时跳过障碍和补扫中局部代价地图变化。[补扫故障注入](scripts/verify_gap_completion.py)还验证了连续两次放弃航点后重规划，以及最后一轮保留后续可达航点。

### 2. Gazebo 五场景端到端实测

[补扫优化后的实测报告](results/gap-recovery-7a194fd/report.md)记录了版本 `7a194fd` 的 **9 轮清扫，9 轮通过，无清扫超时**。客厅和双房间各连续完成 3 轮。目标为 90%，整图按 Gazebo 真值验收，动态障碍分区按任务覆盖率验收。下表列出各场景均值。

| 场景 | 范围 | 通过轮次 | 验收覆盖率 | 清扫用时（秒） | 真值里程（m） | 路径效率 |
|---|---|---:|---:|---:|---:|---:|
| [正式客厅](results/gap-recovery-7a194fd/living/summary.csv) | 整图 | 3/3 | 92.41% | 692.9 | 45.46 | 74.95% |
| [双房间](results/gap-recovery-7a194fd/double-010/summary.csv) | 整图 | 3/3 | 90.34% | 161.7 | 13.84 | 79.03% |
| [障碍岛](results/gap-recovery-7a194fd/islands/summary.csv) | 整图 | 1/1 | 90.82% | 125.7 | 11.03 | 88.86% |
| [窄通道](results/gap-recovery-7a194fd/narrow/summary.csv) | 整图 | 1/1 | 91.77% | 188.2 | 16.14 | 58.33% |
| [动态障碍](results/gap-recovery-7a194fd/dynamic/summary.csv) | 分区 | 1/1 | 91.62% | 116.9 | 5.93 | — |

[上一版实测](results/regression-adffdde/report.md)中，客厅清扫在 900 秒时超时，双房间首轮真值为 88.91%。本轮客厅最慢用时 736.3 秒，有 1 次 Nav2 启动重试。双房间最低真值为 90.29%。窄通道路径效率从 65.69% 降至 58.33%，仍需减少重复行驶。本次未启用 80% 效率门槛。

### 3. 优化覆盖算法 vs 简单弓字形 Baseline（五场景均值）

在相同静态地图、Nav2 参数、机器人几何与 Gazebo 独立真值口径下对照（完整逐场景数据见 [Baseline 对照报告](results/refactor-baseline-20261113/experiments/comparison.md)）：

| 五张地图平均 | 优化覆盖算法 | 简单弓字形 Baseline | 对比变化 |
|---|---:|---:|---:|
| Gazebo 真值覆盖率 | 91.68% | 91.20% | +0.48% |
| 实际行驶里程 | 15.55 m | 20.09 m | **-4.54 m** |
| 达 90% 覆盖里程 | 14.49 m | 17.96 m | **-3.47 m** |
| 路径效率 | 74.51% | 56.61% | **+17.90 pp** |
| 重复行驶率 | 25.63% | 39.55% | **-13.92 pp** |

10/10 轮 Action 执行成功且 Gazebo 真值覆盖率达到 90%。

## 环境、构建与运行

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

终端 1：启动 Gazebo、AMCL、Nav2、清扫应用节点、真值评估器与 RViz2：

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

终端 2：下发整屋清扫 `CleanTask` Action：

```bash
source /opt/ros/jazzy/setup.bash
source install/setup.bash

ros2 action send_goal --feedback \
  /cleaning/task \
  robot_cleaning_interfaces/action/CleanTask \
  "{task_id: 'living-room-demo', mode: 0, regions: [], target_coverage: 0.90, resume_checkpoint: false}"
```

实时查看任务状态与独立真值指标：

```bash
ros2 topic echo /cleaning/state
ros2 topic echo /cleaning/progress
ros2 topic echo /coverage_meter/ratio
ros2 topic echo /coverage_meter/efficiency
```

### 4. 自动化 Benchmark 回归

在工作区根目录执行以下命令。默认按 90% 目标验收四个整图场景和一个动态障碍分区场景，并在双房间场景中验证暂停与恢复。

```bash
scripts/run_cleaning_benchmark.sh --scenario all --exercise-pause \
  --no-gui --odom-source robot_wheels --no-direct-sweep-navigation --through-poses \
  --compare-poses --collision-aware-nav --clearance-control --precise-gap-navigation \
  --target-gap-coverage --gap-efficiency-target 0.8 --guard-gap-goals \
  --open-floor --refine-sweep --timeout 900 --output results/manual-five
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

## 详细技术文档

- [Coverage Planner 与 Nav2 系统调用边界](docs/coverage-nav2-architecture.md)
- [任务管理器重构与 Baseline 实验设计](docs/refactor_and_baseline.md)
- [完整 Baseline 对照数据](results/refactor-baseline-20261113/experiments/comparison.md)
- [CoverageDirectPlanner A/B 实验报告](results/coverage-direct-20261116/strict-ab/ab-report.md)
- [结果目录说明与索引](results/README.md)
