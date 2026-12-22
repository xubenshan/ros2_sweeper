#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Check CleanTask results when a gap plan returns no waypoints."""
from copy import deepcopy
import os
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
from robot_cleaning_interfaces.msg import CoverageStatus, LocalizationHealth
from robot_cleaning_interfaces.srv import ListCleaningEvents, PlanCoverage
from std_msgs.msg import Bool
from tf2_ros import StaticTransformBroadcaster
import yaml

from run_cleaning_benchmark import stop
from verification_manager import map_identity, mock_coverage_tracker, wait_for_action
from verify_navigation import wait


def verify(node, directory):
    geometry = yaml.safe_load((
        get_package_share_path('oomwoo_one') / 'config/robot_geometry.yaml').read_text())
    frames = geometry['frames']
    latched = QoSProfile(depth=1, durability=DurabilityPolicy.TRANSIENT_LOCAL)
    maps = node.create_publisher(OccupancyGrid, 'map', latched)
    coverage = node.create_publisher(CoverageStatus, 'cleaning/coverage_status', latched)
    health = node.create_publisher(LocalizationHealth, 'cleaning/localization_health', 1)
    estop = node.create_publisher(Bool, 'motion/estop_state', latched)
    tasks = ActionClient(node, CleanTask, 'cleaning/task')
    events = node.create_client(ListCleaningEvents, 'cleaning/list_events')
    grid = OccupancyGrid()
    grid.header.frame_id = frames['global']
    grid.info.width = grid.info.height = 10
    grid.info.resolution = .1
    grid.info.origin.orientation.w = 1.
    grid.data = [0] * 100
    maps.publish(grid)
    map_id = mock_coverage_tracker(node, grid)
    tf = StaticTransformBroadcaster(node)
    transform = TransformStamped(header=grid.header, child_frame_id=frames['base_footprint'])
    transform.transform.rotation.w = 1.
    tf.sendTransform(transform)

    def publish_health():
        msg = LocalizationHealth(state=LocalizationHealth.HEALTHY, healthy=True)
        msg.header.stamp = node.get_clock().now().to_msg()
        health.publish(msg)

    def active(_request, reply):
        reply.current_state.id = 3
        return reply

    plans, goals, feedback = [], [], []

    async def plan(request, _reply):
        assert request.map_id == map_id, (request.map_id, map_id)
        response = Future()
        plans.append((request, response))
        reply = await response
        reply.map_id = map_id
        return reply

    async def navigate(goal):
        outcome = Future()
        goals.append(outcome)
        if await outcome:
            goal.succeed()
        else:
            goal.abort()
        return NavigateToPose.Result()

    node.create_timer(.1, publish_health)
    node.create_service(GetState, 'bt_navigator/get_state', active)
    node.create_service(PlanCoverage, 'cleaning/plan_coverage', plan,
                        callback_group=ReentrantCallbackGroup())
    nav = ActionServer(node, NavigateToPose, 'navigate_to_pose', navigate)

    def result(future):
        wait(node, future.done, 8, 'service or action result')
        return future.result()

    def exercise(name, ratio, expected, *, target=.90, retry=False, error=False,
                 empty_initial=False, paused=False, cancel=False, reachable=False,
                 stale_progress=False):
        plans.clear()
        goals.clear()
        feedback.clear()
        task = result(tasks.send_goal_async(CleanTask.Goal(
            task_id=name, mode=CleanTask.Goal.ALL, target_coverage=target),
            feedback_callback=lambda msg: feedback.append(msg.feedback)))
        assert task.accepted
        outcome = task.get_result_async()
        wait(node, lambda: plans, 10, 'initial sweep request')
        assert not plans[0][0].gap_fill
        progress = CoverageStatus(task_id=name, map_id=map_id, coverage=ratio)
        coverage.publish(progress)
        wait(node, lambda: feedback and abs(feedback[-1].coverage - ratio) < 1e-6,
             5, 'coverage feedback')

        initial = PlanCoverage.Response(success=True)
        if not empty_initial:
            pose = PoseStamped(header=grid.header)
            pose.pose.orientation.w = 1.
            pose.pose.position.x = .6
            initial.path.poses = [pose]
        plans[0][1].set_result(initial)
        if not empty_initial:
            wait(node, lambda: goals, 5, 'first navigation goal')
            if stale_progress:
                old_grid = deepcopy(grid)
                old_grid.data[0] = 100
                before = len(feedback)
                coverage.publish(CoverageStatus(
                    task_id=name, map_id=map_identity(old_grid), coverage=1.0))
                wait(node, lambda: len(feedback) >= before + 3, 2, 'stale progress ignored')
                assert all(abs(f.coverage - ratio) < 1e-6 for f in feedback[before:])
            goals[0].set_result(not retry)  # Abandon a goal to create an exclusion.
            wait(node, lambda: len(plans) == 2, 5, 'gap request')
            assert plans[1][0].gap_fill and bool(plans[1][0].excluded) == retry
            if retry:
                plans[1][1].set_result(PlanCoverage.Response(success=True))
                wait(node, lambda: len(plans) == 3, 5, 'one retry without exclusions')
                assert plans[2][0].gap_fill and not plans[2][0].excluded
            if paused:
                estop.publish(Bool(data=True))
                wait(node, lambda: feedback[-1].state == 'PAUSED', 3, 'emergency stop')
            if cancel:
                assert result(task.cancel_goal_async()).goals_canceling
            if reachable:
                # A valid retry must still be executed to pursue the optional margin.
                plans[-1][1].set_result(initial)
                wait(node, lambda: len(goals) == 2, 5, 'reachable gap waypoint')
                ratio = .92
                coverage.publish(CoverageStatus(task_id=name, map_id=map_id, coverage=ratio))
                wait(node, lambda: abs(feedback[-1].coverage - ratio) < 1e-6, 5, 'new progress')
                goals[1].set_result(True)
            else:
                plans[-1][1].set_result(PlanCoverage.Response(
                    success=not error, reason='Planner error' if error else 'No reachable target'))

        response = result(outcome)
        assert response.status == expected, (name, response)
        assert response.result.success == (expected == GoalStatus.STATUS_SUCCEEDED)
        assert abs(response.result.coverage - ratio) < 1e-6
        assert len(goals) == (0 if empty_initial else 2 if reachable else 1)
        history = result(events.call_async(ListCleaningEvents.Request(task_id_filter=name)))
        assert history.success
        codes = [event.code for event in history.events]
        assert 'ILLEGAL_STATE_TRANSITION' not in codes
        checkpoint = Path(directory) / f'{name}.checkpoint'
        if response.result.success:
            assert 'TASK_SUCCEEDED' in codes and 'PLANNING_FAILED' not in codes
            assert not checkpoint.exists()
        elif expected == GoalStatus.STATUS_ABORTED and not empty_initial:
            assert checkpoint.exists()
        if error:
            assert 'Planner error' in response.result.reason
        if paused:
            assert history.events[0].state == 'SUCCEEDED'
            assert sum(e.code == 'STATE_TRANSITION' and e.state == 'RUNNING'
                       for e in history.events) == 1
        print(f'PASS {name}: {response.result.reason}')

    package = 'robot_cleaning_manager'
    binary = Path(get_package_prefix(package)) / 'lib' / package / 'cleaning_task_manager_node'
    manager = subprocess.Popen([
        str(binary), '--ros-args', '-r', f'__ns:={node.get_namespace()}', '-r', '/tf_static:=tf_static',
        '-p', 'use_coverage_planner:=true', '-p', 'navigation_retries:=0',
        '-p', f'checkpoint_dir:={directory}', '-p', f'cleaning_radius:={geometry["cleaning"]["radius_m"]}',
        '-p', f'map_frame:={frames["global"]}', '-p', f'base_frame:={frames["base_footprint"]}',
    ], start_new_session=True)
    try:
        wait_for_action(node, tasks, events, ListCleaningEvents.Request(limit=1),
                        20, 'cleaning task server', manager)
        exercise('above-target', .905, GoalStatus.STATUS_SUCCEEDED)
        exercise('at-target', .90, GoalStatus.STATUS_SUCCEEDED)
        exercise('below-target', .899, GoalStatus.STATUS_ABORTED)
        exercise('stale-map-progress', .899, GoalStatus.STATUS_ABORTED, stale_progress=True)
        exercise('custom-target', .905, GoalStatus.STATUS_ABORTED, target=.95)
        exercise('planner-error', .905, GoalStatus.STATUS_ABORTED, error=True)
        exercise('empty-sweep', .905, GoalStatus.STATUS_ABORTED, empty_initial=True)
        exercise('retry', .905, GoalStatus.STATUS_SUCCEEDED, retry=True)
        exercise('retry-route', .905, GoalStatus.STATUS_SUCCEEDED, retry=True, reachable=True)
        exercise('retry-error', .905, GoalStatus.STATUS_ABORTED, retry=True, error=True)
        exercise('cancel', .905, GoalStatus.STATUS_CANCELED, cancel=True)
        exercise('paused', .905, GoalStatus.STATUS_SUCCEEDED, paused=True)
    finally:
        stop(manager)
        nav.destroy()


if __name__ == '__main__':
    rclpy.init()
    node = rclpy.create_node('verify_gap_completion', namespace=f'/gap_test_{os.getpid()}',
                             cli_args=['--ros-args', '-r', '/tf_static:=tf_static'])
    try:
        with tempfile.TemporaryDirectory(prefix='sweeper-gap-') as directory:
            verify(node, directory)
    finally:
        node.destroy_node()
        rclpy.try_shutdown()
