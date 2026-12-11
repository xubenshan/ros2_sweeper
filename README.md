# ROS 2 自主清扫机器人

![ROS 2 Jazzy](https://img.shields.io/badge/ROS%202-Jazzy-22314E?logo=ros)
![Ubuntu 24.04](https://img.shields.io/badge/Ubuntu-24.04-E95420?logo=ubuntu&logoColor=white)
![C++17](https://img.shields.io/badge/C%2B%2B-17-00599C?logo=cplusplus)
![Nav2](https://img.shields.io/badge/Navigation-Nav2-0A66C2)
![Gazebo](https://img.shields.io/badge/Simulation-Gazebo-F58113)

> 基于 ROS 2 Jazzy、Nav2 和 Gazebo Harmonic 构建的室内自主清扫机器人软件系统（C++17）。覆盖完整工程链路：覆盖路径规划、长任务 Action 状态机与故障恢复、定位健康监控、运动安全仲裁、统一几何配置以及基于 Gazebo 真值的自动化回归验收。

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

1. **长任务 Action 编排与状态机**（`robot_cleaning_manager`）
   - 基于 `CleanTask` Action 和类型安全 `TaskStateMachine` 管理 `WAITING_MAP`、`PLANNING`、`RUNNING`、`PAUSED`、`RECOVERING`、`STOPPING`、`CANCELING` 等全生命周期。
   - 对任务与导航请求引入**代次（generation / sequence）校验**，防止旧任务或已取消目标的晚到回调污染新状态；处理 Nav2 拒绝取消/失联（`cancel_unconfirmed`）与生命周期轮询。
   - 支持暂停/恢复、取消、自定义 `SIGINT`/`SIGTERM` 优雅关机，以及基于 `.tmp` + `rename` 原子落盘和地图哈希校验的检查点续扫。
   - 通过 `PauseOwnership` 严格区分定位异常暂停、人工暂停与急停的所有权，避免人工暂停被自动恢复。
2. **覆盖路径规划与动态补扫**（`robot_coverage_planner`）
   - 基于 `OccupancyGrid`、机器人净空和清扫宽度生成多方向/相位/斜率候选清扫带，结合 Wavefront BFS 连通可达性、射线拉直与面向端点的 2-opt/relocate 顺序优化生成主清扫路径。
   - 运行时依据 TF 位姿持续更新覆盖网格，识别剩余漏扫区域并按覆盖收益与行驶代价规划动态补扫；对实时 costmap 拦截的航点支持局部绕行或临时排除重试。
   - 采用 `MultiThreadedExecutor` + 独立 `CallbackGroup` 隔离耗时规划服务与高频覆盖采样。
   - 实现 `pluginlib` 的 `nav2_core::GlobalPlanner` 可选插件 `CoverageDirectPlanner`（默认关闭，仅在 `direct_sweep_navigation:=true` 时启用，具备完整 costmap 锁与 footprint 碰撞校验及 Navfn 自动回退）。
3. **定位健康监控与静止死锁恢复**（`localization_health_monitor`）
   - 结合 AMCL XY 协方差、TF 连通性与运动时数据新鲜度，通过迟滞阈值与稳定保持窗口判定 `HEALTHY` / `DEGRADED` / `LOST`。
   - 定位丢失时立即暂停导航、停止恢复动作、保存检查点并冻结覆盖率与里程统计，防止定位跳变污染已清扫网格。
   - 解决低速触发 `LOST` 停车后 AMCL 因无位移不更新扫描的恢复死锁：确认静止后限频请求 `request_nomotion_update`，并要求重新获得低协方差新鲜定位证据且通过稳定窗口后才自动续扫。
4. **运动安全仲裁**（`robot_motion_safety`）
   - 集中仲裁导航（`/motion/nav`）、沿边、恢复和遥控速度输入，支持急停锁存、左右碰撞开关前向锁死、速度限幅以及主控心跳看门狗。
5. **单一几何真源与结构化可观测性**
   - `robot_geometry.yaml` 作为机器人半径、轮径、轮距、清扫半径和关键坐标系的唯一来源，由 Bringup 统一注入 Xacro、Gazebo、Nav2、清扫节点和真值评估器，并通过自动化测试校验一致性。
   - 通过 `Reliable + Transient Local` Topic 与 `ListCleaningEvents` 服务发布和检索结构化任务事件。
6. **独立真值验收与自动化回归**（`scripts/`、`oomwoo_ws`）
   - 使用 Gazebo 真值位姿独立计算覆盖率、实际里程、路径效率与重复行驶率，不把规划路径或运行时估算替代真实执行指标。
   - 提供确定性简单弓字形 Baseline 对照，以及导航故障、取消竞态、定位恢复、动态障碍等自动化验证脚本。

## 系统架构

![ROS 2 自主清扫系统架构](docs/assets/system-architecture.drawio.svg)

```text
robot_geometry.yaml -> sweeper.launch.py
        -> Xacro / Gazebo + Nav2 Costmaps + 清扫节点 + 真值评估器

CleanTask Action -> CleaningTaskManager <-> Coverage Planner
                         ├── NavigationExecutor -> Nav2 (Navfn + RPP) -> Motion Safety -> Gazebo Robot
                         ├── CheckpointStore (原子检查点 + 地图哈希校验)
                         └── CleaningEvent (结构化事件日志与查询服务)

AMCL / TF / Odom -> LocalizationHealthMonitor
                         └── Manager 暂停/自动续扫 + Planner 冻结覆盖统计

Gazebo Ground Truth -> Coverage Meter -> 自动化回归与实验报告
                       （独立验收，不参与运行时任务决策）
```

### 导航策略与对照口径

- **默认导航链路**：Nav2 `NavigateToPose` → BT Navigator → Planner Server（`GridBased: nav2_navfn_planner::NavfnPlanner`）→ Controller Server（RPP `FollowPath`）。
- **可选实验插件**：仅显式传入 `direct_sweep_navigation:=true` 时，主清扫阶段启用 `CoverageDirectPlanner` 行为树，对通过中心 cost 与完整 footprint 检查的短连接直连，否则自动回退 Navfn；补扫阶段保持 Navfn。插件逐请求决策通过 `/coverage_direct_planner/events` 统计。详细调用边界见 [`docs/coverage-nav2-architecture.md`](docs/coverage-nav2-architecture.md)。
- **两类对照独立评估**：
  - `Coverage Planner`（`optimized` vs `baseline`）：评价清扫带方向/顺序优化与动态补扫策略。
  - `CoverageDirectPlanner` vs `Navfn`：固定优化版覆盖规划器，仅切换短直连开关进行严格 A/B 对照（因未验证出稳定的跨地图里程优势，默认保持关闭）。

## 仓库结构

```text
.
├── ros2_ws/
│   └── src/
│       ├── robot_cleaning_interfaces/   # CleanTask Action、定位健康与事件接口定义
│       ├── robot_cleaning_manager/      # 任务状态机、Nav2 调度、定位监控、恢复与检查点
│       ├── robot_coverage_planner/      # 覆盖路径规划、动态补扫、Baseline 与 Nav2 插件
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

## 验证与仿真结果

### 1. 单元测试（核心 5 包）

执行 `colcon test` 对 5 个核心清扫功能包完成构建与回归验证，汇总为 **`85 tests, 0 errors, 0 failures, 0 skipped`**（含 71 个 GTest/Pytest 具体测试用例与 14 个 CTest 套件入口），覆盖状态机合法转换、检查点读写、定位迟滞判定、暂停所有权、航点保护、覆盖规划、速度安全策略及几何一致性校验。

### 2. 优化覆盖算法 vs 简单弓字形 Baseline（五场景均值）

使用相同静态地图、Nav2 参数、机器人几何参数与 Gazebo 独立真值评估，完整逐场景数据见 [Baseline 对照报告](results/refactor-baseline-20261113/experiments/comparison.md)：

| 五张地图平均 | 优化覆盖算法 | 简单弓字形 Baseline | 对比变化 |
|---|---:|---:|---:|
| Gazebo 真值覆盖率 | 91.68% | 91.20% | +0.48% |
| 实际行驶里程 | 15.55 m | 20.09 m | **-4.54 m** |
| 达 90% 覆盖里程 | 14.49 m | 17.96 m | **-3.47 m** |
| 路径效率 | 74.51% | 56.61% | **+17.90 pp** |
| 重复行驶率 | 25.63% | 39.55% | **-13.92 pp** |

- 10/10 轮 Action 执行成功，10/10 轮 Gazebo 真值覆盖率达到 90%。
- L 形地图中 Baseline 少行驶 0.60 m，说明跨子区域排序仍有进一步优化空间。

### 3. 窄通道定位恢复与补扫专项验证（2026-11-26）

针对早期窄通道复测中“低速触发定位 `LOST` 停车后 AMCL 停止更新”的死锁问题，引入静止 `request_nomotion_update` 请求、实时 costmap 拦截航点临时排除重试以及默认 4 轮补扫上限，连续复测结果见 [修复与验证记录](results/narrow-recovery-20261126/report.md)：

- **受控低速故障复现**：触发定位暂停后约 `2.20–2.30 s` 自动恢复健康并续扫完成，任务覆盖率 `91.04%`，真值覆盖率 `91.63%`。
- **窄通道整图连续 3 次默认配置复测**：**3/3** Action 成功，任务覆盖率 `90.24%–90.44%`，Gazebo 真值覆盖率 `90.77%–92.56%`（路径效率 `54.21%–61.16%`，受窄通道调头和逐点导航制约）。

### 4. 五场景端到端复测与故障专项（2026-11-21）

| 场景 | 范围 | Action | 真值覆盖率 | 任务覆盖率 | 路径效率 | 最终真值里程 |
|---|---|---|---:|---:|---:|---:|
| 双房间（含人工暂停/恢复） | 整图 | 成功 | 91.94% | 91.54% | 75.30% | 14.53 m |
| 障碍岛 | 整图 | 成功 | 90.50% | 90.94% | 85.19% | 11.50 m |
| 正式客厅 | 整图 | 成功 | 92.53% | 90.88% | 75.55% | 45.09 m |
| 动态障碍（61 次位姿更新） | 分区 | 成功 | 54.41%* | 93.88% | 100.00% | 9.09 m |
| 窄通道（修复前基线） | 整图 | 超时取消 | 33.47% | 31.41% | 100.00% | 3.62 m |

> `*` 动态障碍场景执行的是 `west/east` 分区清扫，真值覆盖率以整图面积为分母，不与分区任务覆盖率直接对比。窄通道定位暂停问题已在 2026-11-26 专项修复并通过 3/3 整图验证。完整复测日志见 [仿真复测报告](results/sim-rerun-20261121-152814/report.md)。

此外，故障注入专项验证覆盖了取消竞态、检查点续扫、Nav2 拒绝取消（约 `8.1 s` 撤销运动授权并安全终止）、Nav2 意外退出（约 `0.375 s` 速度归零）以及结构化事件查询。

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

```bash
python3 scripts/run_cleaning_benchmark.py \
  --scenario living_room \
  --runs 1 \
  --whole-map \
  --no-gui \
  --timeout 900 \
  --coverage-algorithm optimized \
  --odom-source robot_wheels --no-direct-sweep-navigation --compare-poses \
  --collision-aware-nav --clearance-control --precise-gap-navigation \
  --target-gap-coverage --gap-efficiency-target 0.8 --guard-gap-goals \
  --open-floor --refine-sweep \
  --output results/manual-living-room
```

内置场景支持：`living_room`（正式客厅）、`multi_room`（双房间，可加 `--exercise-pause` 测试暂停恢复）、`islands`（障碍岛）、`narrow`（窄通道）、`dynamic`（动态障碍，移除 `--whole-map` 执行分区任务）。

## 详细技术文档

- [Coverage Planner 与 Nav2 系统调用边界](docs/coverage-nav2-architecture.md)
- [任务管理器重构与 Baseline 实验设计](docs/refactor_and_baseline.md)
- [窄通道定位恢复与补扫验证（2026-11-26）](results/narrow-recovery-20261126/report.md)
- [五场景端到端复测报告（2026-11-21）](results/sim-rerun-20261121-152814/report.md)
- [完整 Baseline 对照数据](results/refactor-baseline-20261113/experiments/comparison.md)
- [可选 CoverageDirectPlanner 严格 A/B 报告](results/coverage-direct-20261116/strict-ab/ab-report.md)
- [结果目录说明与索引](results/README.md)
