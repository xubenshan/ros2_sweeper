# 仓库整理后的仿真复测（2026-11-21）

本轮重新构建 15 个应用/仿真依赖包，核心 5 包测试汇总为 `85 tests, 0 errors, 0 failures, 0 skipped`。
该汇总包含 71 个具体测试与 14 个 CTest 入口计数。

五个场景各执行一次任务，有效测量 5/5，Action 成功 4/5；四个整图场景中 1/4 满足单次性能门限。
窄通道本轮触发定位 LOST 后持续暂停，未自动恢复；详见报告中的日志与只读定位观察记录。
单次性能门限要求有效测量、Action 成功、未超时、Gazebo 真值覆盖率 ≥90% 且路径效率 ≥80%。
有效测量仅表示真值指标有效，不代表任务完成；超时取消也单独统计。
每场景仅一个样本，本轮没有运行 `--require-performance`，不能据此声称通过三次重复的性能验收。
双房间暂停/恢复：`pause=True, resume=True`。动态障碍位姿更新确认 61 次。

| 场景 | 范围 | Action | 真值覆盖率 | 任务覆盖率 | 路径效率 | 达真值 90% 里程 | 最终真值里程 | 性能门限 |
|---|---|---|---:|---:|---:|---:|---:|---|
| 双房间 | 整图 | 成功 | 91.94% | 91.54% | 75.30% | 12.22 m | 14.53 m | 未通过 |
| 窄通道 | 整图 | 超时取消 | 33.47% | 31.41% | 100.00% | — m | 3.62 m | 未通过 |
| 障碍岛 | 整图 | 成功 | 90.50% | 90.94% | 85.19% | 11.50 m | 11.50 m | 通过 |
| 正式客厅 | 整图 | 成功 | 92.53% | 90.88% | 75.55% | 40.83 m | 45.09 m | 未通过 |
| 动态障碍 | 分区 | 成功 | 54.41% | 93.88% | 100.00% | — m | 9.09 m | 不适用（分区） |

## 配置与复现

实际命令保存于 [run.sh](run.sh)，阶段退出码见 [exit-codes.tsv](exit-codes.tsv)，起止时间见 [progress.log](progress.log)。

默认 Navfn + RPP，Coverage Planner=`optimized`，轮式里程计，Gazebo 独立真值验收，关闭 GUI/RViz。开启碰撞感知导航、净空速度调节、精确补扫、目标保护、open-floor/refine-sweep；补扫最多三轮，任务墙钟上限 900 秒。双房间额外检查暂停恢复。

四个静态场景为整图任务；动态障碍为分区任务。每场景一次有效清扫，不混入历史 baseline 样本，不作算法收益比较。不同场景使用独立 ROS domain 和 Gazebo partition，依次运行。

本轮清扫场景启动失败尝试数：0；原始失败结果与重试日志完整保留。首次或重试的实际 domain 和启动参数见对应 result.json。

[source-sha256.json](source-sha256.json) 记录运行前源码和脚本哈希，运行后逐文件核对一致；[head.txt](head.txt) 记录当时 HEAD。本轮复测基于稳定源码整理后的工作区状态执行。

重新复测时请复制 run.sh 并修改 `OUT` 为新目录，避免覆盖本次证据。也可按根 README 中的单场命令运行。

## 逐场结果与限制

### 双房间

原始结果：[result.json](multi_room/multi_room/run-1/result.json)。Action 状态 `4`，有效测量 `True`，超时 `False`。

任务原因：`Coverage target reached with completion margin`。 导航目标成功/失败/取消：40/0/1；任务失败或跳过 waypoint：5；补扫轮数：3。

### 窄通道

原始结果：[result.json](narrow/narrow/run-1/result.json)。Action 状态 `5`，有效测量 `True`，超时 `True`。

任务原因：`Task canceled`。 导航目标成功/失败/取消：11/0/1；任务失败或跳过 waypoint：0；补扫轮数：0。

本轮日志在 completed=11 时记录 `Localization LOST: localization pose stale while robot is moving`，任务转入 PAUSED。只读采样见 [定位观察记录](narrow-localization-observation.json)：8 秒内 AMCL 位姿样本数为零、机器人线速度和角速度均为零，健康状态等待新的定位证据。这些记录说明暂停未恢复的现场状态，尚不能单独证明 AMCL 停更的根因。未手动恢复或修改定位参数。

### 障碍岛

原始结果：[result.json](islands/islands/run-1/result.json)。Action 状态 `4`，有效测量 `True`，超时 `False`。

任务原因：`Coverage target reached; completion margin not reached within gap-fill limit; skipped goals after navigation failures=4`。 导航目标成功/失败/取消：37/0/0；任务失败或跳过 waypoint：4；补扫轮数：3。

### 正式客厅

原始结果：[result.json](living_room/living_room/run-1/result.json)。Action 状态 `4`，有效测量 `True`，超时 `False`。

任务原因：`Coverage target reached; completion margin not reached within gap-fill limit; skipped goals after navigation failures=15`。 导航目标成功/失败/取消：128/0/0；任务失败或跳过 waypoint：15；补扫轮数：3。

### 动态障碍

原始结果：[result.json](dynamic/dynamic/run-1/result.json)。Action 状态 `4`，有效测量 `True`，超时 `False`。

任务原因：`Coverage target reached with completion margin`。 导航目标成功/失败/取消：21/0/2；任务失败或跳过 waypoint：4；补扫轮数：2。

该场执行 `west/east` 分区任务，任务覆盖率的分母与整图 Gazebo 真值不同；不纳入整图性能达标统计。

### 可选 Direct 启动检查

`nav_ready=True, success=True`。仅验证插件加载、Nav2 生命周期与 Action 就绪，没有执行 Direct 清扫，也没有重跑 Direct/Navfn A/B。

## 证据

- [重新构建日志](build.log)
- [重新运行核心测试日志](test.log)
- [测试汇总](test-result.log)
- [逐场汇总 CSV](rerun-summary.csv)
- [逐场汇总 JSON](rerun-summary.json)

各场景子目录包含完整 result.json、启动日志、CSV 轨迹、导航目标与规划消息、覆盖网格，以及生成场景的地图和 world。正式客厅使用项目已有场景资源。结果目录有独立的 Git 保留例外，行政进程文件不参与提交。
