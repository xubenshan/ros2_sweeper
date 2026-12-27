# 用 CMW 监测和记录清扫网格

[场景实测和压力测试](../results/cmw-grid-e53f57e/report.md) · [ROS 2 使用指南](usage.md) · [CMW 冻结版](https://github.com/xubenshan/cmw/tree/freeze-e53f57e)

`robot_cmw_bridge` 是可选的同机监测包。启动后可以看到每次网格更新对应的任务 ID、帧号、覆盖率和里程，退出后可以核对完整网格和两条订阅队列的统计。原来的清扫启动命令、Nav2、速度仲裁和故障处理均保持原样。

```text
覆盖规划节点 ── ROS 2 /cleaning/coverage_status ──► grid_bridge 进程
                                                     │
                                             CMW 共享内存
                                                     │
                                              grid_receiver 进程
                                            ┌────────┴────────┐
                                     monitor 节点         recorder 节点
                                     显示最新网格统计      写入完整网格
```

桥接只订阅已有的 [CoverageStatus](../ros2_ws/src/robot_cleaning_interfaces/msg/CoverageStatus.msg)。它使用可靠、Transient Local 的 ROS 2 订阅。覆盖节点在任务启动、进入新格或覆盖新区域时发布网格，静止或暂停期间没有固定帧率。每次启动监测脚本都会分配独立的 CMW 通道，先等两个订阅就绪再启动桥接，便于读取发布者保留的最新一帧。

## 编译

先按[主项目说明](usage.md#编译与单元测试)编译扫地机器人。在仓库根目录执行以下命令。CMW 需要 Git、UUID 开发库及 Fast DDS、Fast CDR、foonathan_memory，当前构建默认从 ROS 2 Jazzy 安装目录查找依赖。已在同级目录保留冻结版 CMW 时，可跳过克隆。

```bash
git clone --branch freeze-e53f57e --single-branch https://github.com/xubenshan/cmw.git ../cmw
```

```bash
source /opt/ros/jazzy/setup.bash
source install/local_setup.bash
export CMW_PATH="$(realpath ../cmw)"
MAKEFLAGS=-j2 colcon build --symlink-install --packages-select robot_cmw_bridge \
  --cmake-args -DCMAKE_BUILD_TYPE=Release -DBUILD_TESTING=ON -DCMW_SOURCE_DIR="$CMW_PATH"
source install/local_setup.bash
```

配置时将 CMW 中受版本控制的非 Markdown 文件与冻结提交逐一比对，库在扫地机器人工作区的构建目录内编译。首次构建不提供 `CMW_SOURCE_DIR` 时只启用网格编解码测试，常规 CI 也走这条路径。CMW 配置路径会缓存在 CMake 中。

## 接入正在运行的清扫任务

在与机器人相同的 ROS 域内打开新终端，进入扫地机器人仓库。

```bash
source install/setup.bash
export CMW_PATH="$(realpath ../cmw)"
python3 scripts/run_cmw_monitor.py
```

按 Ctrl+C 关闭监测。两个进程都不发布控制指令。每次运行的独立目录为 `log/cmw-monitor.*`，路径会在启动时打印。记录文件随网格更新持续增长。

| 输出文件 | 内容 |
|---|---|
| `bridge.csv` | ROS 回调时间、源时间戳、网格字节数及发送状态。非法输入标为 invalid，不分配序号 |
| `monitor.csv`、`recorder.csv` | 接收序号、回调入口延迟、已清扫及目标格数、覆盖率和路径长度 |
| `grids.bin` | 每条记录由 4 字节无符号帧长和一帧 CMW1 数据组成，保留标识、地图几何、时间和全部网格 |
| `queues.csv` | 正常退出后写入各订阅的接收、出队、丢弃、阻塞、超时和无效帧计数 |

[网格格式和校验逻辑](../ros2_ws/src/robot_cmw_bridge/include/robot_cmw_bridge/grid.hpp)使用本机字节序。128 字节固定头后紧跟任务、地图、坐标系标识与有符号网格，每帧上限 32 MiB。接收端从共享块直接读网格，用已清扫格数除以目标格数复算覆盖率，排除值为 -1 的非目标格。ROS 消息填入共享块和写入文件仍有复制。零拷贝只适用于 CMW 进程间传输。

## 复现实验

在已加载工作区并设置 `CMW_PATH` 的终端中执行。使用空闲的 ROS 域，分开运行 Gazebo 和压力测试。

```bash
export ROS_AUTOMATIC_DISCOVERY_RANGE=LOCALHOST ROS_DOMAIN_ID=82
colcon test --packages-select robot_cmw_bridge --return-code-on-test-failure
colcon test-result --test-result-base build/robot_cmw_bridge --verbose
python3 scripts/run_cmw_monitor.py --verify --domain 86
ros2 run robot_cmw_bridge verify_bridge.py --benchmark --count 180 --repeat 3 \
  --output "$(mktemp -d "$PWD/log/cmw-stress.XXXXXX")"
```

- **快速回归** 检查编解码、截断和非法输入、跨进程网格逐字节一致性、两种记录等待策略和已暂停任务的首帧接收。
- **Gazebo 回归** 调用已有双房间整图基准，包含暂停和恢复。保留原有 Action、独立真值覆盖率和超时判定，再核对两路完整序号、二进制记录及最后一帧与 ROS 网格逐格相同。结果位于 `summary.csv` 和 `bridge-summary.json`。
- **受控压测** 用同一组 256 × 256 合成网格测试 ROS 2 字节数组转发、CMW RTPS、普通共享内存和零拷贝共享内存。慢记录实验只改变记录订阅的 `fanout_wait_capacity`，比较监控端在一个周期内收到的帧数。每组保留目录、逐帧记录与汇总表。默认三轮需约 220 MiB 空间。

监控端采用 `KEEP_LATEST`，允许在突发负载下跳过旧网格。记录端采用 `BLOCK`，队列深度 1，独立等待容量 8，超时 100 ms。长时间阻塞仍可能导致丢帧或耗尽共享块。重启监测会创建新的记录，历史网格不会自动补发。

### 关闭桥接的 Gazebo 对照

不启动监测进程，在同一台机器上单独运行清扫项目的基准程序，保持与接入组相同的场景参数。验收用 Gazebo 真值，`--gap-efficiency-target` 用于补扫规划。路径效率 80% 属于额外性能指标。

```bash
out=$(mktemp -d "$PWD/log/cmw-control.XXXXXX")
scripts/run_cleaning_benchmark.sh --scenario multi_room --whole-map --exercise-pause \
  --no-gui --odom-source robot_wheels --no-direct-sweep-navigation --through-poses \
  --compare-poses --collision-aware-nav --clearance-control --precise-gap-navigation \
  --target-gap-coverage --gap-efficiency-target 0.8 --guard-gap-goals --open-floor \
  --refine-sweep --timeout 900 --startup-retries 0 --domain 89 --output "$out"
```

接入组会在保存的网格可用时分别计算 `bridge_passed` 和 `regression_passed`。即使网格传输完整，只要原始清扫验收未通过，`--verify` 仍返回非零退出码。
