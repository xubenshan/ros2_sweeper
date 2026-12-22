#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Exercise emergency stops and loss of the localization health stream."""
import os
from pathlib import Path
import subprocess
import tempfile
import time

from action_msgs.msg import GoalStatus
from ament_index_python.packages import get_package_prefix, get_package_share_path
from geometry_msgs.msg import PoseStamped, TransformStamped, Twist
from lifecycle_msgs.srv import GetState
from nav2_msgs.action import NavigateToPose
from nav_msgs.msg import OccupancyGrid
import rclpy
from rclpy.action import ActionClient, ActionServer, CancelResponse
from rclpy.callback_groups import ReentrantCallbackGroup
from rclpy.qos import DurabilityPolicy, QoSProfile
from rclpy.task import Future
from robot_cleaning_interfaces.action import CleanTask
from robot_cleaning_interfaces.msg import CleaningEvent, CoverageStatus, LocalizationHealth
from robot_cleaning_interfaces.srv import ListCleaningEvents, PlanCoverage
from std_msgs.msg import Bool, String
from std_srvs.srv import SetBool, Trigger
from tf2_ros import StaticTransformBroadcaster
import yaml

from run_cleaning_benchmark import stop
from verification_manager import mock_coverage_tracker, wait_for_action
from verify_navigation import wait


def verify(node, directory, processes):
    latched = QoSProfile(depth=10, durability=DurabilityPolicy.TRANSIENT_LOCAL)
    events, feedback, sources, active, goals, plans = [], [], [], [], [], []
    node.create_subscription(CleaningEvent, 'cleaning/events', events.append, latched)
    node.create_subscription(String, 'motion/source', lambda m: sources.append(m.data), latched)
    node.create_subscription(Bool, 'cleaning/active', lambda m: active.append(m.data), latched)
    maps = node.create_publisher(OccupancyGrid, 'map', latched)
    health = node.create_publisher(LocalizationHealth, 'cleaning/localization_health', latched)
    coverage = node.create_publisher(CoverageStatus, 'cleaning/coverage_status', latched)
    tasks = ActionClient(node, CleanTask, 'cleaning/task')
    estop = node.create_client(SetBool, 'motion/estop')
    pause = node.create_client(Trigger, 'cleaning/pause')
    resume = node.create_client(Trigger, 'cleaning/resume')
    release_plan = Future()
    finish_nav = None

    # Keep sending commands even when the task is paused. Only the isolated
    # arbiter under test receives them and its output never reaches /cmd_vel.
    speeds = []
    node.create_subscription(Twist, 'test_output', lambda m: speeds.append(m.linear.x), 10)
    velocity = node.create_publisher(Twist, 'fake_nav', 10)
    command = Twist()
    command.linear.x = .1
    node.create_timer(.05, lambda: velocity.publish(command))

    def publish_health():
        health_msg.header.stamp = node.get_clock().now().to_msg()
        health.publish(health_msg)

    def navigator_state(_request, reply):
        reply.current_state.id = 3
        return reply

    async def plan(request, reply):
        assert request.map_id == map_id, (request.map_id, map_id)
        plans.append(request)
        await release_plan
        target = PoseStamped(header=request.start.header)
        target.pose.orientation.w = 1.0
        target.pose.position.x = .6
        reply.path.poses = [target]
        reply.map_id = map_id
        reply.success = True
        return reply

    async def navigate(goal):
        nonlocal finish_nav
        goals.append(goal)
        finish_nav = Future()
        await finish_nav
        if goal.is_cancel_requested:
            goal.canceled()
        else:
            goal.succeed()
        return NavigateToPose.Result()

    node.create_service(GetState, 'bt_navigator/get_state', navigator_state)
    node.create_service(PlanCoverage, 'cleaning/plan_coverage', plan,
                        callback_group=ReentrantCallbackGroup())
    nav = ActionServer(node, NavigateToPose, 'navigate_to_pose', navigate,
                       cancel_callback=lambda _: CancelResponse.ACCEPT)

    def result(future):
        wait(node, future.done, 8, 'service or action response')
        return future.result()

    def expect_pause():
        wait(node, lambda: feedback[-1].state == 'PAUSED', 3, 'paused feedback')
        start = len(feedback)
        wait(node, lambda: len(feedback) >= start + 3, 3, 'continued paused feedback')
        assert all(msg.state == 'PAUSED' for msg in feedback[-3:])
        assert not goals and not any(active) and 'nav' not in sources

    def acknowledge_cancel():
        wait(node, lambda: goals[-1].is_cancel_requested, 2, 'Nav2 cancel request')
        finish_nav.set_result(None)
        wait(node, lambda: goals[-1].status == GoalStatus.STATUS_CANCELED, 2, 'Nav2 canceled')

    def check_health_timeout(*, auto_resume):
        before = len(events)
        goal_count = len(goals)
        progress = feedback[-1].coverage
        pulse.cancel()
        publish_health()
        started = time.monotonic()
        wait(node, lambda: any(e.code == 'LOCALIZATION_LOST' for e in events[before:]) and
             feedback[-1].state == 'PAUSED' and not active[-1] and speeds[-1] == 0 and
             (not auto_resume or sources[-1:] == ['none']),
             1.3, 'localization timeout and zero velocity')
        elapsed = time.monotonic() - started
        assert .95 <= elapsed <= 1.3
        if auto_resume:
            # Motion must be revoked before Nav2 acknowledges cancellation.
            acknowledge_cancel()
            assert float(checkpoint.read_bytes().splitlines()[0].split()[-1]) == progress

        # Stale coverage and one fresh health message cannot restore motion.
        first_feedback, first_speed = len(feedback), len(speeds)
        coverage.publish(CoverageStatus(task_id=task_id, map_id=map_id, coverage=.75))
        publish_health()
        started = time.monotonic()
        wait(node, lambda: time.monotonic() - started >= .3, 1, 'isolated health sample')
        assert not result(resume.call_async(Trigger.Request())).success
        wait(node, lambda: time.monotonic() - started >= 1.2, 2, 'second interruption')
        assert feedback[first_feedback:] and all(
            f.state == 'PAUSED' and f.coverage == progress for f in feedback[first_feedback:])
        assert speeds[first_speed:] and not any(speeds[first_speed:])
        assert len(goals) == goal_count

        before = len(events)
        started = time.monotonic()
        pulse.reset()
        publish_health()
        wait(node, lambda: any(e.code == 'LOCALIZATION_RECOVERED' for e in events[before:]),
             4, 'stable health stream')
        assert time.monotonic() - started >= 1.95
        if not auto_resume:
            recovered = time.monotonic()
            wait(node, lambda: time.monotonic() - recovered >= .4, 2, 'manual pause retained')
            assert len(goals) == goal_count and not active[-1] and feedback[-1].state == 'PAUSED'
            assert result(resume.call_async(Trigger.Request())).success
        wait(node, lambda: len(goals) == goal_count + 1 and active[-1] and speeds[-1] > 0,
             3, 'navigation resumed')
        assert goals[-1].request.pose.pose == goals[0].request.pose.pose
        print(f'Health timeout after {elapsed:.3f}s, auto_resume={auto_resume}')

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
        ('robot_motion_safety', 'cmd_vel_arbiter', [
            '-r', 'motion/nav:=fake_nav', '-r', 'cmd_vel:=test_output',
        ]),
        ('robot_cleaning_manager', 'cleaning_task_manager_node', [
            '-p', 'use_coverage_planner:=true', '-p', f'checkpoint_dir:={directory}',
            '-p', f'cleaning_radius:={geometry["cleaning"]["radius_m"]}',
            '-p', f'map_frame:={frames["global"]}', '-p', f'base_frame:={frames["base_footprint"]}',
        ]),
    ):
        binary = Path(get_package_prefix(package)) / 'lib' / package / name
        processes.append(subprocess.Popen([
            str(binary), '--ros-args', '-r', f'__ns:={node.get_namespace()}',
            '-r', '/tf_static:=tf_static', *args,
        ], start_new_session=True))

    probe = node.create_client(ListCleaningEvents, 'cleaning/list_events')
    wait_for_action(node, tasks, probe, ListCleaningEvents.Request(limit=1), 15, 'task server')
    wait(node, lambda: estop.service_is_ready() and speeds and
         pause.service_is_ready() and resume.service_is_ready() and maps.get_subscription_count(),
         15, 'manager and arbiter')
    health_msg = LocalizationHealth(state=LocalizationHealth.HEALTHY, healthy=True)
    health_msg.header.frame_id = frames['global']
    pulse = node.create_timer(.1, publish_health)
    publish_health()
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
    map_id = mock_coverage_tracker(node, grid)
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
    health_msg.state, health_msg.healthy = LocalizationHealth.LOST, False
    publish_health()
    wait(node, lambda: any(e.code == 'LOCALIZATION_LOST' for e in events), 5, 'localization loss')
    release_plan.set_result(None)
    wait(node, lambda: any(e.code == 'SWEEP_PLAN_READY' for e in events), 5, 'delayed route')
    expect_pause()
    assert checkpoint.read_bytes().startswith(b'sweeper-v1 ')
    health_msg.state, health_msg.healthy = LocalizationHealth.HEALTHY, True
    publish_health()
    wait(node, lambda: any(e.code == 'LOCALIZATION_RECOVERED' for e in events), 5, 'recovery')
    expect_pause()
    check_health_timeout(auto_resume=False)  # Emergency stop owns the pause.
    coverage.publish(CoverageStatus(task_id=task_id, map_id=map_id, coverage=.25))
    wait(node, lambda: feedback[-1].coverage == .25, 3, 'progress before interruption')
    check_health_timeout(auto_resume=True)
    assert result(pause.call_async(Trigger.Request())).success
    acknowledge_cancel()
    check_health_timeout(auto_resume=False)  # Operator owns the pause.
    coverage.publish(CoverageStatus(task_id=task_id, map_id=map_id, coverage=1.0))
    wait(node, lambda: feedback[-1].coverage == 1.0, 5, 'coverage received')
    finish_nav.set_result(None)
    assert result(outcome).status == GoalStatus.STATUS_SUCCEEDED
    assert len(goals) == 3 and len(plans) == 1
    assert not any(e.code == 'ILLEGAL_STATE_TRANSITION' for e in events)
    nav.destroy()
    print('PASS: emergency and manual stops held, only localization pauses auto-resumed')


def main():
    rclpy.init()
    node = rclpy.create_node('verify_estop', namespace=f'/estop_test_{os.getpid()}',
                             cli_args=['--ros-args', '-r', '/tf_static:=tf_static'])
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
