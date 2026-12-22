#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Exercise motion interlocks with a Nav2 server that keeps driving and rejects cancellation."""
from contextlib import ExitStack
import json
import os
from pathlib import Path
import subprocess
import tempfile
import time

from action_msgs.msg import GoalStatus
from ament_index_python.packages import get_package_prefix, get_package_share_path
from geometry_msgs.msg import PoseStamped, TransformStamped, Twist
from lifecycle_msgs.msg import State
from lifecycle_msgs.srv import GetState
from nav2_msgs.action import NavigateThroughPoses, NavigateToPose
from nav_msgs.msg import OccupancyGrid
import rclpy
from rclpy.action import ActionClient, ActionServer, CancelResponse
from rclpy.callback_groups import ReentrantCallbackGroup
from rclpy.qos import DurabilityPolicy, QoSProfile
from rclpy.task import Future
from robot_cleaning_interfaces.action import CleanTask
from robot_cleaning_interfaces.msg import CoverageStatus, LocalizationHealth
from robot_cleaning_interfaces.srv import ListCleaningEvents, PlanCoverage
from std_srvs.srv import Trigger
from tf2_ros import StaticTransformBroadcaster
import yaml

from run_cleaning_benchmark import stop
from verification_manager import mock_coverage_tracker, wait_for_action
from verify_navigation import wait


def exercise(case, cleanup):
    node = rclpy.create_node('nav_cancel_timeout_test',
                             namespace=f'/cancel_test_{os.getpid()}_{case}',
                             cli_args=['--ros-args', '-r', '/tf_static:=tf_static'])
    cleanup.callback(node.destroy_node)
    directory = cleanup.enter_context(tempfile.TemporaryDirectory(prefix='sweeper-cancel-'))
    geometry = yaml.safe_load((
        get_package_share_path('oomwoo_one') / 'config/robot_geometry.yaml').read_text())
    frames = geometry['frames']
    reached, cancel_requests, outputs = [], [], []
    active = True
    hold_reply = False
    release_reply = Future()

    async def navigator_state(_request, reply):
        nonlocal hold_reply
        reply.current_state.id = (
            State.PRIMARY_STATE_ACTIVE if active else State.PRIMARY_STATE_INACTIVE)
        if hold_reply:
            hold_reply = False
            await release_reply
        return reply

    def reject_cancel(_goal):
        cancel_requests.append(time.monotonic())
        return CancelResponse.REJECT

    def plan(request, reply):
        assert request.map_id == map_id, (request.map_id, map_id)
        reply.map_id = map_id
        for x in ((.3, .6, .9) if case == 'batch_coverage' else (.6,)):
            pose = PoseStamped(header=request.start.header)
            pose.pose.position.x = x
            pose.pose.orientation.w = 1.
            reply.path.poses.append(pose)
        reply.success = True
        return reply

    node.create_service(GetState, 'bt_navigator/get_state', navigator_state,
                        callback_group=ReentrantCallbackGroup())
    node.create_service(PlanCoverage, 'cleaning/plan_coverage', plan)
    for action, name in ((NavigateToPose, 'navigate_to_pose'),
                         (NavigateThroughPoses, 'navigate_through_poses')):
        server = ActionServer(
            node, action, name, execute_callback=lambda _: None,
            handle_accepted_callback=reached.append, cancel_callback=reject_cancel)
        cleanup.callback(server.destroy)
    latched = QoSProfile(depth=1, durability=DurabilityPolicy.TRANSIENT_LOCAL)
    map_publisher = node.create_publisher(OccupancyGrid, 'map', latched)
    grid = OccupancyGrid()
    grid.header.frame_id = frames['global']
    grid.info.width = grid.info.height = 10
    grid.info.resolution = .1
    grid.info.origin.orientation.w = 1.0
    grid.data = [0] * 100
    map_publisher.publish(grid)
    map_id = mock_coverage_tracker(node, grid)
    tf = StaticTransformBroadcaster(node)
    transform = TransformStamped(header=grid.header, child_frame_id=frames['base_footprint'])
    transform.transform.rotation.w = 1.
    tf.sendTransform(transform)
    coverage = node.create_publisher(CoverageStatus, 'cleaning/coverage_status', latched)
    health_publisher = node.create_publisher(
        LocalizationHealth, 'cleaning/localization_health', latched)
    health = LocalizationHealth(state=LocalizationHealth.HEALTHY, healthy=True)
    health.header.frame_id = frames['global']

    def publish_health():
        health.header.stamp = node.get_clock().now().to_msg()
        health_publisher.publish(health)

    node.create_timer(.1, publish_health)
    # Keep driving throughout the rejected cancel so the velocity watchdog cannot mask a bug.
    nav = node.create_publisher(Twist, 'fake_nav', 10)
    command = Twist()
    command.linear.x = .1
    drive = node.create_timer(.05, lambda: nav.publish(command))
    node.create_subscription(Twist, 'test_output', lambda msg: outputs.append(
        (time.monotonic(), msg.linear.x, msg.angular.z)), 10)
    tasks = ActionClient(node, CleanTask, 'cleaning/task')
    pause = node.create_client(Trigger, 'cleaning/pause')
    resume = node.create_client(Trigger, 'cleaning/resume')
    events = node.create_client(ListCleaningEvents, 'cleaning/list_events')

    def launch(package, name, *args):
        binary = Path(get_package_prefix(package)) / 'lib' / package / name
        process = subprocess.Popen([
            str(binary), '--ros-args', '-r', f'__ns:={node.get_namespace()}', *args,
        ], start_new_session=True)
        cleanup.callback(stop, process)
        return process

    def result(future):
        wait(node, future.done, 12, f'{case} service or action result')
        return future.result()

    def check_stop(started):
        stopped = next((i for i, (_, x, z) in enumerate(outputs) if x == z == 0.0), None)
        assert stopped is not None, (case, 'no stop command')
        # The zero command may arrive before the Nav2 cancel callback.
        latency = max(0.0, outputs[stopped][0] - started)
        assert latency <= .2, (case, 'late stop', latency)
        assert all(x == z == 0.0 for _, x, z in outputs[stopped:]), (case, 'motion resumed')
        return latency

    launch('robot_motion_safety', 'cmd_vel_arbiter',
           '-r', 'motion/nav:=fake_nav', '-r', 'cmd_vel:=test_output')
    # The task server can become ready before the arbiter. Establish the velocity
    # path before starting a manager with a one-second navigation deadline.
    wait(node, lambda: outputs and nav.get_subscription_count() > 0,
         15, 'arbiter input and output')
    # Shorten only the limit under test, keeping the normal cancel and lifecycle grace periods.
    limits = {'navigation_timeout': ['-p', 'navigation_timeout_s:=1'],
              'no_progress': ['-p', 'progress_timeout_s:=1']}
    manager = launch(
        'robot_cleaning_manager', 'cleaning_task_manager_node',
        '-r', '/tf_static:=tf_static', '-r', '/tf:=tf',
        '-p', 'use_coverage_planner:=true', '-p', f'checkpoint_dir:={directory}',
        '-p', f'cleaning_radius:={geometry["cleaning"]["radius_m"]}',
        '-p', f'map_frame:={frames["global"]}', '-p', f'base_frame:={frames["base_footprint"]}',
        *limits.get(case, []))
    wait_for_action(node, tasks, events, ListCleaningEvents.Request(limit=1),
                    20, 'task server', manager)
    interlocks = ('cleaning/state', 'cleaning/motion_enabled', 'cleaning/heartbeat')
    wait(node, lambda: all(node.count_publishers(t) and node.count_subscribers(t)
                           for t in interlocks), 15, 'manager and arbiter topics')
    task = result(tasks.send_goal_async(CleanTask.Goal(
        task_id=case, mode=CleanTask.Goal.ALL, target_coverage=.90)))
    assert task.accepted
    outcome = task.get_result_async()
    wait(node, lambda: outcome.done() or (reached and outputs and outputs[-1][1] > .05),
         15, 'Nav2 goal and nonzero arbiter output')
    assert not outcome.done(), outcome.result()
    outputs.clear()
    report = {}
    reason = 'Nav2 did not acknowledge cancel; motion authority revoked'
    started = time.monotonic()
    if case == 'map_change':
        grid.data[0] = 100
        map_publisher.publish(grid)
        reason = 'Map changed during task'
    elif case == 'pause':
        assert result(pause.call_async(Trigger.Request())).success
    elif case == 'batch_coverage':
        assert len(reached[0].request.poses) == 3
        coverage.publish(CoverageStatus(task_id=case, map_id=map_id, coverage=.93))
    elif case == 'inactive':
        # Deliver a stale ACTIVE response after the newer INACTIVE response.
        hold_reply = True
        wait(node, lambda: not hold_reply, 2, 'delayed lifecycle reply')
        outputs.clear()
        started = time.monotonic()
        active = False
        wait(node, lambda: outputs and outputs[-1][1] == 0., 1, 'stop on INACTIVE')
        release_reply.set_result(None)
        wait(node, lambda: outputs and outputs[-1][0] >= started + .5, 2, 'brief outage')
        # Reactivation must discard cached commands and wait for fresh input.
        drive.cancel()
        active = True
        reactivated = time.monotonic()
        wait(node, lambda: outputs[-1][0] >= reactivated + .25, 2, 'stale speed blocked')
        report['brief_outage_time_to_zero_s'] = check_stop(started)
        drive.reset()
        wait(node, lambda: outputs[-1][1] > .05, 2, 'fresh navigation speed')
        assert not cancel_requests and not outcome.done() and len(reached) == 1
        outputs.clear()
        started = time.monotonic()
        active = False
        reason = 'Nav2 stopped during the cleaning task'

    wait(node, lambda: cancel_requests, 8, f'{case} Nav2 cancel request')
    if case in limits:
        started = cancel_requests[0]
    if case == 'pause':
        assert not result(resume.call_async(Trigger.Request())).success
    if case == 'inactive':
        assert cancel_requests[0] - started >= 5, 'lost the Nav2 grace period'
    response = result(outcome)
    finished = time.monotonic()
    assert response.status == GoalStatus.STATUS_ABORTED, response
    assert response.result.reason == reason, response
    wait(node, lambda: outputs and outputs[-1][0] >= finished, 1, 'output after abort')
    latency = check_stop(started)
    assert len(reached) == 1
    history = result(events.call_async(ListCleaningEvents.Request(task_id_filter=case)))
    assert history.success and any(e.state == 'STOPPING' for e in history.events)
    assert not any(e.code == 'ILLEGAL_STATE_TRANSITION' for e in history.events)
    report.update(action_status=response.status, reason=reason, time_to_zero_s=latency,
                  failure_after_s=finished - started, navigation_goals=len(reached))
    return report


def main():
    rclpy.init()
    report = {}
    try:
        for case in ('pause', 'map_change', 'navigation_timeout', 'no_progress',
                     'batch_coverage', 'inactive'):
            with ExitStack() as cleanup:
                report[case] = exercise(case, cleanup)
        print(json.dumps(report, indent=2))
    finally:
        rclpy.try_shutdown()


if __name__ == '__main__':
    main()
