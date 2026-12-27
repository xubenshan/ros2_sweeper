# ROS 2 自主清扫机器人

![ROS 2 Jazzy](https://img.shields.io/badge/ROS%202-Jazzy-22314E?logo=ros)
![Ubuntu 24.04](https://img.shields.io/badge/Ubuntu-24.04-E95420?logo=ubuntu&logoColor=white)
![C++17](https://img.shields.io/badge/C%2B%2B-17-00599C?logo=cplusplus)
![Nav2](https://img.shields.io/badge/Navigation-Nav2-0A66C2)
![Gazebo](https://img.shields.io/badge/Simulation-Gazebo-F58113)

基于 ROS 2 和 Nav2 的室内清扫机器人仿真系统，支持整图清扫和分区清扫。机器人根据栅格地图规划路线，边走边记录已覆盖区域。主扫结束后，机器人会自动返回漏扫区域进行补扫。

在 RViz2 中可以实时查看机器人位置、规划路线和已覆盖区域。任务支持暂停和恢复，节点重启后也能从保存的进度继续清扫。

![Gazebo 客厅仿真与 RViz2 清扫过程](docs/assets/sweeper-demo.gif)

## 清扫效果

![客厅、双房间和障碍岛的清扫轨迹示例，绿色为已覆盖区域，橙色为漏扫区域](docs/assets/core-traces.png)

在客厅、双房间和障碍岛三种场景下，机器人均达到了 **90% 的覆盖率目标**。覆盖率和里程根据 Gazebo 记录的实际轨迹计算。

| 场景 | 清扫任务 | 运行次数 | 平均覆盖率 | 平均里程 | 平均用时 |
|---|---|---:|---:|---:|---:|
| 客厅 | 绕开家具，补扫家具之间的空隙 | 3 | **92.41%** | 45.46 m | 692.9 s |
| 双房间 | 穿过门洞，清扫两个房间 | 3 | **90.34%** | 13.84 m | 161.7 s |
| 障碍岛 | 绕行三个独立障碍物 | 1 | **90.82%** | 11.03 m | 125.7 s |

## 系统架构

![清扫任务管理、覆盖规划、Nav2 导航与运动控制](docs/assets/system-architecture.drawio.svg)

| 模块 | 功能 |
|---|---|
| [任务管理](ros2_ws/src/robot_cleaning_manager/src/cleaning_task_manager.cpp) | 通过 [`CleanTask` Action](ros2_ws/src/robot_cleaning_interfaces/action/CleanTask.action) 接收任务并反馈清扫进度，将当前航点和覆盖网格保存到检查点。 |
| [覆盖规划](ros2_ws/src/robot_coverage_planner/src/coverage_plan.cpp) | 在可达区域内选择清扫带的方向和起点。用 Wavefront 计算补扫点之间的绕障距离，再用 2-opt 优化补扫顺序。 |
| [导航执行](ros2_ws/src/robot_cleaning_manager/src/navigation_executor.cpp) | 将平滑路段的航点交给 Nav2 连续跟踪，急弯处切换到单点导航。发生碰撞时取消当前导航，脱困后继续执行未完成的航点。 |
| [定位监控](ros2_ws/src/robot_cleaning_manager/src/localization_health_monitor.cpp) | 根据 AMCL 位姿协方差和 TF 更新时间判断定位状态。定位丢失时暂停清扫，冻结覆盖统计。 |
| [运动控制](ros2_ws/src/robot_motion_safety/src/cmd_vel_arbiter.cpp) | 统一处理导航、沿边、遥控和脱困指令，收到急停信号或检测到控制指令超时时停车。 |

可选的 [CMW 清扫监测与记录](docs/cmw.md) 将清扫网格通过共享内存交给独立进程。实时监控与磁盘记录分别订阅同一份网格，可以[对照记录变慢时的监控延迟](results/cmw-grid-e53f57e/report.md)。默认启动不依赖 CMW。

## 快速启动

### 编译

在 Ubuntu 24.04 上安装 ROS 2 Jazzy 和[项目依赖](docs/usage.md#安装依赖)，然后在仓库根目录执行。

```bash
source /opt/ros/jazzy/setup.bash
colcon build --symlink-install --parallel-workers 3 \
  --packages-up-to robot_sweeper_bringup oomwoo_gazebo oomwoo_sim_support
```

### 启动仿真

```bash
source install/setup.bash
ros2 launch robot_sweeper_bringup sweeper.launch.py implementation:=cpp rviz:=true evaluate:=true
```

### 开始清扫

等待 Nav2 就绪，在仓库根目录打开另一个终端，发送整图清扫任务，目标覆盖率为 90%。

```bash
source install/setup.bash
ros2 action send_goal --feedback /cleaning/task robot_cleaning_interfaces/action/CleanTask \
  "{task_id: demo, mode: 0, target_coverage: 0.90}"
```

终端会持续显示任务状态、覆盖率和航点进度。

[运行与测试指南](docs/usage.md) · [导航架构](docs/coverage-nav2-architecture.md) · [实验数据](results/README.md)
