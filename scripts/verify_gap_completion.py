#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Check CleanTask completion, navigation retries and collision recovery."""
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
from rclpy.action import ActionClient, ActionServer, CancelResponse
from rclpy.callback_groups import ReentrantCallbackGroup
from rclpy.qos import DurabilityPolicy, QoSProfile
from rclpy.task import Future
from robot_cleaning_interfaces.action import CleanTask
from robot_cleaning_interfaces.msg import CoverageStatus, LocalizationHealth
from robot_cleaning_interfaces.srv import ListCleaningEvents, PlanCoverage
from std_msgs.msg import Bool, String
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
    contact = node.create_publisher(String, 'motion/contact', latched)
    motion = []
    node.create_subscription(Bool, 'cleaning/motion_enabled',
                             lambda msg: motion.append(msg.data), latched)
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
        goals.append((goal.request.pose.pose.position.x, outcome, goal))
        success = await outcome
        if goal.is_cancel_requested:
            goal.canceled()
        elif success:
            goal.succeed()
        else:
            goal.abort()
        return NavigateToPose.Result()

    node.create_timer(.1, publish_health)
    node.create_service(GetState, 'bt_navigator/get_state', active)
    node.create_service(PlanCoverage, 'cleaning/plan_coverage', plan,
                        callback_group=ReentrantCallbackGroup())
    nav = ActionServer(node, NavigateToPose, 'navigate_to_pose', navigate,
                       cancel_callback=lambda _: CancelResponse.ACCEPT)

    def result(future):
        wait(node, future.done, 8, 'service or action result')
        return future.result()

    def start_task(name, target):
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
        return task, outcome

    def route(*positions):
        reply = PlanCoverage.Response(success=True)
        for x in positions:
            pose = PoseStamped(header=grid.header)
            pose.pose.orientation.w = 1.
            pose.pose.position.x = x
            reply.path.poses.append(pose)
        return reply

    def exercise(name, ratio, expected, *, target=.90, retry=False, error=False,
                 empty_initial=False, paused=False, cancel=False, reachable=False,
                 stale_progress=False):
        task, outcome = start_task(name, target)
        progress = CoverageStatus(task_id=name, map_id=map_id, coverage=ratio)
        coverage.publish(progress)
        wait(node, lambda: feedback and abs(feedback[-1].coverage - ratio) < 1e-6,
             5, 'coverage feedback')

        initial = route() if empty_initial else route(.6)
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
            goals[0][1].set_result(not retry)
            if retry:
                # Exhaust the sweep retry to create an exclusion.
                wait(node, lambda: len(goals) == 2, 5, 'sweep retry')
                assert goals[1][0] == goals[0][0]
                goals[1][1].set_result(False)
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
                before = len(goals)
                plans[-1][1].set_result(initial)
                wait(node, lambda: len(goals) > before, 5, 'reachable gap waypoint')
                ratio = 1.0
                coverage.publish(CoverageStatus(task_id=name, map_id=map_id, coverage=ratio))
                wait(node, lambda: abs(feedback[-1].coverage - ratio) < 1e-6, 5, 'new progress')
                goals[-1][1].set_result(True)
            else:
                plans[-1][1].set_result(PlanCoverage.Response(
                    success=not error, reason='Planner error' if error else 'No reachable target'))

        response = result(outcome)
        assert response.status == expected, (name, response)
        assert response.result.success == (expected == GoalStatus.STATUS_SUCCEEDED)
        assert abs(response.result.coverage - ratio) < 1e-6
        assert len(goals) == (0 if empty_initial else 1 + int(retry) + int(reachable))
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

    def exercise_stalled_gaps():
        name = 'stalled-gaps'
        _, outcome = start_task(name, .90)

        def next_goal(index, x):
            wait(node, lambda: len(goals) > index or outcome.done(), 5, f'goal at x={x}')
            assert not outcome.done(), outcome.result()
            position, pending, _ = goals[index]
            assert position == x, (index, position, x)
            return pending

        plans[0][1].set_result(route(.1))
        next_goal(0, .1).set_result(True)
        wait(node, lambda: len(plans) == 2, 5, 'first gap plan')
        assert plans[1][0].gap_fill and not plans[1][0].excluded

        # On the first pass the two failures must replace the route before x=.4.
        plans[1][1].set_result(route(.2, .3, .4))
        next_goal(1, .2).set_result(False)
        next_goal(2, .3).set_result(False)
        wait(node, lambda: len(plans) == 3 or len(goals) > 3, 5, 'early gap replan')
        assert len(plans) == 3 and len(goals) == 3
        request, reply = plans[2]
        assert request.gap_fill and [p.x for p in request.excluded] == [.2, .3]

        # On the last pass the same failure streak must leave x=.8 executable.
        reply.set_result(route(.5, .6, .8))
        next_goal(3, .5).set_result(False)
        next_goal(4, .6).set_result(False)
        last = next_goal(5, .8)
        coverage.publish(CoverageStatus(task_id=name, map_id=map_id, coverage=.90))
        wait(node, lambda: feedback and abs(feedback[-1].coverage - .90) < 1e-6,
             5, 'target reached at the last waypoint')
        last.set_result(True)
        response = result(outcome)
        assert response.status == GoalStatus.STATUS_SUCCEEDED and response.result.success, response
        assert response.result.completed_waypoints == 2 and response.result.failed_waypoints == 4
        assert len(plans) == 3 and len(goals) == 6
        print(f'PASS {name}: early replan and reachable final waypoint')

    def exercise_contact_recovery():
        name = 'contact-recovery'
        _, outcome = start_task(name, .90)
        wait(node, lambda: contact.get_subscription_count() > 0, 5, 'bumper subscription')

        def active_goal(index, x):
            wait(node, lambda: len(goals) > index and motion and motion[-1],
                 6, f'authorized navigation to x={x}')
            position, pending, handle = goals[index]
            assert position == x, (index, position, x)
            return pending, handle

        # An interrupted sweep goal must be canceled and retried exactly once.
        plans[0][1].set_result(route(.1))
        first, handle = active_goal(0, .1)
        contact.publish(String(data='right'))
        wait(node, lambda: handle.is_cancel_requested, 3, 'cancel after collision')
        first.set_result(False)
        contact.publish(String(data='clear'))
        retry, _ = active_goal(1, .1)
        retry.set_result(True)
        wait(node, lambda: len(plans) == 2, 5, 'gap request after retry')
        assert plans[1][0].gap_fill and not plans[1][0].excluded

        plans[1][1].set_result(route(.2, .3, .4))
        for index, x in enumerate((.2, .3, .4), start=2):
            pending, _ = active_goal(index, x)
            if x == .4:
                coverage.publish(CoverageStatus(task_id=name, map_id=map_id, coverage=1.0))
                wait(node, lambda: feedback[-1].coverage == 1.0, 3, 'target reached')
            pending.set_result(True)
            # The falling edge follows success, before the next dispatch or route completion.
            wait(node, lambda: not motion[-1], 3, 'motion revoked after success')
            if x in (.2, .4):
                contact.publish(String(data='right'))
                wait(node, lambda: feedback[-1].state == 'RECOVERING' and
                     feedback[-1].completed_waypoints == index, 3, f'late contact after x={x}')
                contact.publish(String(data='clear'))

        response = result(outcome)
        assert response.status == GoalStatus.STATUS_SUCCEEDED and response.result.success, response
        assert response.result.completed_waypoints == 4 and response.result.failed_waypoints == 0
        history = result(events.call_async(ListCleaningEvents.Request(task_id_filter=name)))
        assert history.success
        codes = [event.code for event in history.events]
        assert codes.count('COLLISION_RECOVERY') == 3 and codes.count('NAVIGATION_RETRY') == 1
        assert 'ILLEGAL_STATE_TRANSITION' not in codes and 'NAVIGATION_GOAL_ABANDONED' not in codes
        print(f'PASS {name}: retried interrupted sweep, preserved next and final gap waypoints')

    package = 'robot_cleaning_manager'
    binary = Path(get_package_prefix(package)) / 'lib' / package / 'cleaning_task_manager_node'
    manager = subprocess.Popen([
        str(binary), '--ros-args', '-r', f'__ns:={node.get_namespace()}', '-r', '/tf_static:=tf_static',
        '-p', 'use_coverage_planner:=true', '-p', 'navigation_retries:=1', '-p', 'max_gap_passes:=2',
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
        exercise_stalled_gaps()
        exercise_contact_recovery()
        # The emergency stop remains latched after this task completes.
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
