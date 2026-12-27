# ROS 2 自主清扫机器人

![ROS 2 Jazzy](https://img.shields.io/badge/ROS%202-Jazzy-22314E?logo=ros)
![Ubuntu 24.04](https://img.shields.io/badge/Ubuntu-24.04-E95420?logo=ubuntu&logoColor=white)
![C++17](https://img.shields.io/badge/C%2B%2B-17-00599C?logo=cplusplus)
![Nav2](https://img.shields.io/badge/Navigation-Nav2-0A66C2)
![Gazebo](https://img.shields.io/badge/Simulation-Gazebo-F58113)

室内清扫机器人仿真系统，支持整图与分区清扫、动态补扫、碰撞恢复和断点续扫。

[快速启动](#快速启动) · [系统架构图](docs/assets/system-architecture.drawio.svg) · [构建与测试](docs/usage.md) · [实验记录](results/README.md)

## 三张地图上的整图清扫

![正式客厅、双房间和障碍岛的 Gazebo 真值轨迹与覆盖区域](docs/assets/core-traces.png)

图为[早期单轮轨迹](results/README.md#首页三图的轨迹来源)。后续[整图验收](results/gap-recovery-7a194fd/report.md)中，**7 轮清扫的 Gazebo 真值覆盖率均达到 90%**。

| 场景 | 验证内容 | 通过轮次 | 平均真值覆盖率 | 平均里程 | 平均用时 |
|---|---|---:|---:|---:|---:|
| [正式客厅](results/gap-recovery-7a194fd/living/summary.csv) | 家具绕行、补扫重规划 | 3/3 | **92.41%** | 45.46 m | 692.9 s |
| [双房间](results/gap-recovery-7a194fd/double-010/summary.csv) | 穿越门洞、暂停与恢复 | 3/3 | **90.34%** | 13.84 m | 161.7 s |
| [障碍岛](results/gap-recovery-7a194fd/islands/summary.csv) | 绕行三个独立障碍物 | 1/1 | **90.82%** | 11.03 m | 125.7 s |

[五图对照实验](results/README.md#覆盖策略与弓字形基线)中，两种策略均达到 90% 覆盖率。优化策略比弓字形基线**平均少走 22.6%**（20.09 m → 15.55 m）。

## 核心实现

- [覆盖规划](ros2_ws/src/robot_coverage_planner/src/coverage_plan.cpp)　搜索清扫带方向和起始偏移量，用 Wavefront 距离和 2-opt 优化补扫顺序。
- [导航执行](ros2_ws/src/robot_cleaning_manager/src/waypoint_batcher.cpp)　根据转角和代价地图将航点分批发给 Nav2，急弯处切换为单点导航。
- [任务管理](ros2_ws/src/robot_cleaning_manager/src/cleaning_task_manager.cpp)　通过 `CleanTask` Action 管理任务进度，[碰撞恢复](results/dynamic-f03ad76/report.md)后从被中断的航点继续。
- [运动安全](ros2_ws/src/robot_motion_safety/src/cmd_vel_arbiter.cpp)　仲裁导航、沿边、遥控和脱困指令，急停或控制源失联时停车。

![Gazebo 与 RViz2 清扫演示](docs/assets/sweeper-demo.gif)

## 快速启动

按[运行指南](docs/usage.md)完成编译，在仓库根目录打开两个终端。

```bash
# 终端 1 · 启动客厅仿真和 RViz2
source install/setup.bash
ros2 launch robot_sweeper_bringup sweeper.launch.py implementation:=cpp rviz:=true evaluate:=true
```

```bash
# 终端 2 · 等待 Nav2 就绪后下发整图清扫任务
source install/setup.bash
ros2 action send_goal --feedback /cleaning/task robot_cleaning_interfaces/action/CleanTask \
  "{task_id: demo, mode: 0, target_coverage: 0.90}"
```
