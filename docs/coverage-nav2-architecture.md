# Coverage Planner 与 Nav2 系统架构

本文描述系统默认配置与可选插件配置的调用边界。默认全局规划器为 `NavfnPlanner`，执行层通过 `WaypointBatcher` 将连续平滑航点合批并调用 Nav2 `NavigateThroughPoses`，在急弯或单点回退场景下调用 `NavigateToPose`。`CoverageDirectPlanner` 作为显式开关启用的主清扫可选插件。

```mermaid
flowchart LR
    Launch[sweeper.launch.py\nuse_through_poses=true]
    Action[CleanTask Action]
    Manager[CleaningTaskManager\n状态机 / 补扫 / 检查点]
    Coverage[Coverage Planner\n清扫带规划 + 2-opt 补扫]
    Batcher[WaypointBatcher\n转角与代价地图合批]
    Executor[NavigationExecutor\nNavigateThroughPoses / NavigateToPose]
    BT[BT Navigator\n合批与按需重规划行为树]
    Planner[Planner Server]
    Navfn[GridBased\nNavfnPlanner 默认]
    Direct[CoverageDirect\n可选短直连插件]
    Fallback[Navfn fallback]
    Controller[Controller Server\nRPP FollowPath]
    Safety[Motion Safety\n速度仲裁 / 急停 / 看门狗]
    Robot[Gazebo Robot]
    Truth[Gazebo truth\n独立覆盖与里程验收]
    Records[waypoints / navigation_goals\n/plan / planner events]

    Launch --> Manager
    Action --> Manager
    Manager <--> Coverage
    Manager --> Batcher --> Executor
    Executor --> BT
    BT --> Planner
    Planner --> Navfn
    Planner -. direct_sweep_navigation=true .-> Direct
    Direct -->|安全直连| Controller
    Direct -->|回退| Fallback
    Fallback --> Controller
    Navfn --> Controller
    Controller --> Safety --> Robot
    Robot --> Truth
    Manager --> Records
    Planner --> Records
    Truth --> Records
```

## 默认与可选路径

- **连续航点合批**：`WaypointBatcher` 按最大航点数、段长、最大转向角（45°）、最小非相邻点间距和实时代价地图将连续无障碍航点合批，交由 `NavigateThroughPoses` 连续跟踪；急弯、单点与批次失败回退自动切换为 `NavigateToPose`。
- **行为树重规划策略**：`NavigateThroughPoses` 行为树将 `RemovePassedGoals` 半径设为 `0.20 m`（补扫 `0.18 m`）并置于 `RateController(0.333 Hz)` 之前，实现已通过航点实时回传与低频全局重规划；单点 `NavigateToPose` 采用 `IsPathValid` 按需重规划行为树，仅在目标更新或路径失效时触发重规划。
- **全局规划器**：默认使用 `GridBased`（`nav2_navfn_planner::NavfnPlanner`）。传入 `direct_sweep_navigation:=true` 时，主清扫阶段追加 `CoverageDirect` 插件，对通过中心 cost 与完整 footprint 检查的短连接返回直线，否则自动回退 Navfn；补扫阶段保持 `GridBased`。
- **路径跟踪**：Controller Server 使用 RPP `FollowPath` 跟踪全局路径，运动指令统一经过 `Motion Safety` 仲裁后输出到底盘。

## 观测数据边界

Coverage Planner 航点、Nav2 `/plan` 和 Gazebo 真值记录统一在 `map` 坐标系中分析；TF 残差按对应仿真时间戳查询 `map <- base_footprint`。实际行驶里程、达 90% 覆盖里程、路径效率与重复行驶率由独立的 Gazebo 真值轨迹计算，`/cleaning/covered_grid` 仅用于清扫应用层的运行时覆盖统计与动态补扫。

规划器决策统计来自 `CoverageDirectPlanner::createPlan()` 的运行时事件流，记录每次请求的直连命中、拒绝原因与 Navfn 回退计数。
