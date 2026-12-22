#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Exercise the manager and arbiter with a delayed map and a delayed plan."""
from pathlib import Path
import subprocess
import tempfile

from action_msgs.msg import GoalStatus
from ament_index_python.packages import get_package_prefix, get_package_share_path
from geometry_msgs.msg import PoseStamped, TransformStamped
from lifecycle_msgs.srv import GetState
from nav2_msgs.action import NavigateToPose
from nav_msgs.msg import OccupancyGrid
import rclpy
from rclpy.action import ActionClient, ActionServer
from rclpy.callback_groups import ReentrantCallbackGroup
from rclpy.qos import DurabilityPolicy, QoSProfile
from rclpy.task import Future
from robot_cleaning_interfaces.action import CleanTask
from robot_cleaning_interfaces.msg import CleaningEvent, CoverageStatus, LocalizationHealth
from robot_cleaning_interfaces.srv import BeginCoverage, PlanCoverage
from std_msgs.msg import Bool, String
from std_srvs.srv import SetBool, Trigger
from tf2_ros import StaticTransformBroadcaster
import yaml

from run_cleaning_benchmark import stop
from verify_navigation import wait


def verify(node, directory, processes):
    latched = QoSProfile(depth=10, durability=DurabilityPolicy.TRANSIENT_LOCAL)
    events, feedback, sources, active, goals, plans = [], [], [], [], [], []
    node.create_subscription(CleaningEvent, '/cleaning/events', events.append, latched)
    node.create_subscription(String, '/motion/source', lambda m: sources.append(m.data), latched)
    node.create_subscription(Bool, '/cleaning/active', lambda m: active.append(m.data), latched)
    maps = node.create_publisher(OccupancyGrid, '/map', latched)
    health = node.create_publisher(LocalizationHealth, '/cleaning/localization_health', latched)
    coverage = node.create_publisher(CoverageStatus, '/cleaning/coverage_status', latched)
    tasks = ActionClient(node, CleanTask, '/cleaning/task')
    estop = node.create_client(SetBool, '/motion/estop')
    resume = node.create_client(Trigger, '/cleaning/resume')
    release_plan, finish_nav = Future(), Future()

    def navigator_state(_request, reply):
        reply.current_state.id = 3
        return reply

    async def plan(request, reply):
        plans.append(request)
        await release_plan
        target = PoseStamped(header=request.start.header)
        target.pose.orientation.w = 1.0
        target.pose.position.x = .6
        reply.path.poses = [target]
        reply.success = True
        return reply

    async def navigate(goal):
        goals.append(goal.request)
        await finish_nav
        goal.succeed()
        return NavigateToPose.Result()

    node.create_service(GetState, '/bt_navigator/get_state', navigator_state)
    node.create_service(BeginCoverage, '/cleaning/begin_coverage',
                        lambda req, res: BeginCoverage.Response(success=True))
    node.create_service(PlanCoverage, '/cleaning/plan_coverage', plan,
                        callback_group=ReentrantCallbackGroup())
    nav = ActionServer(node, NavigateToPose, '/navigate_to_pose', navigate)

    def result(future):
        wait(node, future.done, 8, 'service or action response')
        return future.result()

    def expect_pause():
        wait(node, lambda: feedback[-1].state == 'PAUSED', 3, 'paused feedback')
        start = len(feedback)
        wait(node, lambda: len(feedback) >= start + 3, 3, 'continued paused feedback')
        assert all(msg.state == 'PAUSED' for msg in feedback[-3:])
        assert not goals and not any(active) and 'nav' not in sources

    geometry = yaml.safe_load((
        get_package_share_path('oomwoo_one') / 'config' / 'robot_geometry.yaml').read_text())
    frames = geometry['frames']
    tf = StaticTransformBroadcaster(node)
    transform = TransformStamped()
    transform.header.frame_id = frames['global']
    transform.child_frame_id = frames['base_footprint']
    transform.transform.rotation.w = 1.0
    tf.sendTransform(transform)
    for package, name, args in (
        ('robot_motion_safety', 'cmd_vel_arbiter', []),
        ('robot_cleaning_manager', 'cleaning_task_manager_node', [
            '--ros-args', '-p', 'use_coverage_planner:=true', '-p', f'checkpoint_dir:={directory}',
            '-p', f'cleaning_radius:={geometry["cleaning"]["radius_m"]}',
            '-p', f'map_frame:={frames["global"]}', '-p', f'base_frame:={frames["base_footprint"]}',
        ]),
    ):
        binary = Path(get_package_prefix(package)) / 'lib' / package / name
        processes.append(subprocess.Popen([str(binary), *args], start_new_session=True))

    wait(node, lambda: tasks.server_is_ready() and estop.service_is_ready() and
         resume.service_is_ready() and maps.get_subscription_count(), 15, 'manager and arbiter')
    healthy = LocalizationHealth(state=LocalizationHealth.HEALTHY, healthy=True)
    health.publish(healthy)
    task_id = 'estop-test'
    checkpoint = Path(directory) / f'{task_id}.checkpoint'
    checkpoint.write_text('previous checkpoint')
    task = result(tasks.send_goal_async(CleanTask.Goal(task_id=task_id, mode=CleanTask.Goal.ALL),
                                        feedback_callback=lambda msg: feedback.append(msg.feedback)))
    assert task.accepted
    outcome = task.get_result_async()
    wait(node, lambda: feedback and feedback[-1].state == 'WAITING_MAP', 5, 'waiting for map')
    assert result(estop.call_async(SetBool.Request(data=True))).success
    wait(node, lambda: any(e.code == 'EMERGENCY_STOP' for e in events), 5, 'stop acknowledged')
    grid = OccupancyGrid()
    grid.header.frame_id = frames['global']
    grid.info.width = grid.info.height = 10
    grid.info.resolution = .1
    grid.info.origin.orientation.w = 1.0
    grid.data = [0] * 100
    maps.publish(grid)
    expect_pause()
    assert not result(resume.call_async(Trigger.Request())).success
    assert result(estop.call_async(SetBool.Request(data=False))).success
    expect_pause()
    assert not plans and checkpoint.read_text() == 'previous checkpoint'
    assert result(resume.call_async(Trigger.Request())).success

    wait(node, lambda: bool(plans), 8, 'initial plan request')
    assert not plans[0].gap_fill
    assert result(estop.call_async(SetBool.Request(data=True))).success
    wait(node, lambda: any(e.code == 'EMERGENCY_STOP' and e.state == 'PLANNING'
                           for e in events), 5, 'stop during planning')
    assert result(estop.call_async(SetBool.Request(data=False))).success
    expect_pause()
    assert not result(resume.call_async(Trigger.Request())).success
    health.publish(LocalizationHealth(state=LocalizationHealth.LOST, healthy=False))
    wait(node, lambda: any(e.code == 'LOCALIZATION_LOST' for e in events), 5, 'localization loss')
    release_plan.set_result(None)
    wait(node, lambda: any(e.code == 'SWEEP_PLAN_READY' for e in events), 5, 'delayed route')
    expect_pause()
    assert checkpoint.read_bytes().startswith(b'sweeper-v1 ')
    health.publish(healthy)
    wait(node, lambda: any(e.code == 'LOCALIZATION_RECOVERED' for e in events), 5, 'recovery')
    expect_pause()
    assert result(resume.call_async(Trigger.Request())).success
    wait(node, lambda: goals and 'nav' in sources and any(active), 5, 'explicit resume')
    coverage.publish(CoverageStatus(task_id=task_id, coverage=1.0))
    wait(node, lambda: feedback[-1].coverage == 1.0, 5, 'coverage received')
    finish_nav.set_result(None)
    assert result(outcome).status == GoalStatus.STATUS_SUCCEEDED
    assert len(goals) == len(plans) == 1
    assert not any(e.code == 'ILLEGAL_STATE_TRANSITION' for e in events)
    nav.destroy()
    print('PASS: map arrival, delayed planning and localization recovery require manual resume')


def main():
    rclpy.init()
    node = rclpy.create_node('verify_estop')
    processes = []
    with tempfile.TemporaryDirectory(prefix='sweeper-estop-') as directory:
        try:
            verify(node, directory, processes)
        finally:
            for process in reversed(processes):
                stop(process)
            node.destroy_node()
            rclpy.try_shutdown()


if __name__ == '__main__':
    main()
