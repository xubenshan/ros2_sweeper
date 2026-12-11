# 稳定版本整理与验收（2026-11-21）

## 范围与备份

- 稳定源码基于 `383583ca4d45a1e49125f87694293201fbe0432b`。没有创建提交或推送。
- 整理前工作区干净，`main` 指向 `ec3bbc58f1db339d70b62f7352c456cf43522b5d`。
- 整理前历史与实验目录（含十个 `coverage-aware-*` 原始实验目录及完整 Git bundle）已离线归档保存，不再混入主线工作树。
- 主线重置了规划器、Bringup、benchmark、README 和架构文档到基线内容，再更新本次稳定版文档。

## 保留与移除

保留 Coverage Planner 优化版和 baseline、动态补扫、任务状态机、NavigationExecutor、暂停/恢复、
取消与代次保护、检查点续扫、Motion Safety、定位健康监控、Nav2 行为树/RPP，以及 Gazebo 真值验收。
`CoverageDirectPlanner` 保留为可选插件，仅在 `direct_sweep_navigation:=true` 时对主清扫短连接
进行完整 footprint/cost 检查；失败回退 Navfn。默认插件仍是
`GridBased: nav2_navfn_planner::NavfnPlanner`。

从当前运行代码移除 CoverageAware A*、多候选路线、覆盖收益评分、覆盖网格规划器订阅及其 Launch/
benchmark 开关。没有新增算法，也没有把未证实收益的策略设为默认。

保留轨迹分析、Nav2 `/plan` pose 记录、Coverage waypoint/导航目标记录、Gazebo 真值轨迹和覆盖网格
对比、坐标分析、baseline 汇总、取消/超时、导航故障、暂停/恢复等测试工具。benchmark 的短直连事件
字段保留；插件实际决策从事件 topic 统计，不从路径形状推断。

根目录 `.gitignore` 现在忽略 `/build/`、`/install/`、`/log/`，也涵盖 `ros2_ws` 中的构建输出。
根目录 4,856 个旧生成文件已经 `git rm --cached`，本地目录及文件保留。新建构建产物不会进入 Git。

## 构建与测试

在项目根目录执行：

```bash
source /opt/ros/jazzy/setup.bash
colcon build --symlink-install --cmake-force-configure --parallel-workers 3 \
  --packages-up-to robot_sweeper_bringup oomwoo_gazebo oomwoo_sim_support
source install/setup.bash
colcon test --packages-select robot_cleaning_interfaces robot_cleaning_manager \
  robot_coverage_planner robot_motion_safety robot_sweeper_bringup \
  --event-handlers console_direct+
colcon test-result --test-result-base build --all --verbose
```

结果：15 个应用/仿真依赖包构建完成。5 个核心 ROS 包测试汇总 `85 tests, 0 errors, 0 failures, 0 skipped`。
其中 71 个具体断言测试，另有 14 个 CTest 套件入口计数，不能把两个层级相加当作 99 个独立断言。
`verify_cancel_timeout.py` 额外通过：Nav2 拒绝取消时任务约 8.10 秒后撤销运动授权并以失败结束。

日志保存在同目录 `build.log`、`test.log`、`test-result.log` 和 `cancel-timeout.log`。
默认 Navfn 与显式 Direct 的启动检查原始 JSON/日志分别在 `startup-navfn/`、`startup-direct/`
及对应 `.log` 文件中。

## Gazebo 回归

两次 benchmark 均使用 `robot_wheels` 里程、`optimized` Coverage Planner、Navfn 全局规划器、
`collision_aware_nav`、`clearance_control`、精确补扫、目标保护和最多三轮 gap-fill；
关闭 GUI，独立 Gazebo truth evaluator 开启。每场景一个有效清扫样本，不构成统计显著性或跨地图
稳定性能结论。原始命令/日志、地图、CSV 与 `result.json` 位于本目录两个场景文件夹。

| 场景 | Action | Gazebo 真值覆盖 | Coverage task 覆盖 | 达真值 90% 里程 | 最终真值里程 | Nav2 目标 | 结论 |
|---|---|---:|---:|---:|---:|---:|---|
| 双房间 | 成功 | 91.66% | 90.86% | 12.14 m | 13.68 m | 成功 42，失败 0，取消 1 | 清扫成功；效率 79.97%，略低于 80% 门限 |
| 窄通道 | 失败 | 91.17% | 89.84% | 16.48 m | 16.73 m | 成功 45，失败 0；manager 另记 10 个失败/跳过 waypoint | gap-fill 达上限，Coverage task 未到 90%；不可记为成功 |

双房间启用了 `exercise_pause`，日志确认暂停与恢复均发生。任务的 42 个导航目标均成功，1 次取消
对应暂停后的目标更换。任务结果原文为“Coverage target reached; completion margin not reached within
gap-fill limit”，Action 为成功；但性能门限仍未通过。

窄通道的首次 readiness 检查失败（Nav2 服务不可用），自动重试后完成了一次有效测量；聚合 benchmark
命令返回非零。有效样本仍是任务失败：运行未到墙钟超时，gap-fill 三轮耗尽，10 个 waypoint 被跳过，
Coverage task 仅 89.84%。独立 Gazebo truth 曾达到 90.11%（16.48 m），最终 91.17%，但不能据此
改写 Action 失败或 Coverage task 未达标结论。运行数据记录 183 条全局 plan 消息，其中 138 条为重规划；

Startup-only checks: benchmark `--startup-only --no-gui` started the default Navfn setup (domain 84)
and the optional direct setup (domain 85); both reported `nav_ready=true, success=true`. This validates
Gazebo/Nav2 lifecycle, action-server readiness, and plugin loading only, not full direct-navigation behavior.
