#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Exercise delayed, mismatched and changing maps with the real manager and planner."""
from copy import deepcopy
import os
from pathlib import Path
import subprocess
import tempfile
import time

from action_msgs.msg import GoalStatus
from ament_index_python.packages import get_package_prefix, get_package_share_path
from geometry_msgs.msg import PoseStamped, TransformStamped
from lifecycle_msgs.srv import GetState
from nav2_msgs.action import NavigateToPose
from nav_msgs.msg import OccupancyGrid
import rclpy
from rclpy.action import ActionClient, ActionServer, CancelResponse
from rclpy.qos import DurabilityPolicy, QoSProfile
from rclpy.task import Future
from robot_cleaning_interfaces.action import CleanTask
from robot_cleaning_interfaces.msg import CoverageStatus, LocalizationHealth
from robot_cleaning_interfaces.srv import BeginCoverage, ListCleaningEvents, PlanCoverage
from std_msgs.msg import Bool, String
from std_srvs.srv import Trigger
from tf2_ros import StaticTransformBroadcaster
import yaml

from run_cleaning_benchmark import stop
from verification_manager import wait_for_action
from verify_navigation import wait


def verify(node, directory, processes):
    geometry = yaml.safe_load((
        get_package_share_path('oomwoo_one') / 'config/robot_geometry.yaml').read_text())
    frames = geometry['frames']
    latched = QoSProfile(depth=1, durability=DurabilityPolicy.TRANSIENT_LOCAL)
    maps = node.create_publisher(OccupancyGrid, 'map', latched)
    delayed = node.create_publisher(OccupancyGrid, 'planner_map', latched)
    health = node.create_publisher(LocalizationHealth, 'cleaning/localization_health', 1)
    estop = node.create_publisher(Bool, 'motion/estop_state', latched)
    resume = node.create_client(Trigger, 'cleaning/resume')
    tasks = ActionClient(node, CleanTask, 'cleaning/task')
    events = node.create_client(ListCleaningEvents, 'cleaning/list_events')
    begin = node.create_client(BeginCoverage, 'cleaning/begin_coverage')
    plan = node.create_client(PlanCoverage, 'cleaning/plan_coverage')
    goals, samples, map_ids = [], [], []
    finish_nav = None
    node.create_subscription(String, 'cleaning/planner_map_id',
                             lambda m: map_ids.append(m.data), latched)
    node.create_subscription(CoverageStatus, 'cleaning/coverage_status', samples.append, latched)
    grid = OccupancyGrid()
    grid.header.frame_id = frames['global']
    grid.info.width = grid.info.height = 16
    grid.info.resolution = .1
    grid.info.origin.orientation.w = 1.
    grid.data = [0] * 256
    tf = StaticTransformBroadcaster(node)
    pose = TransformStamped(header=grid.header, child_frame_id=frames['base_footprint'])
    pose.transform.translation.x = pose.transform.translation.y = .8
    pose.transform.rotation.w = 1.
    tf.sendTransform(pose)

    def publish_health():
        msg = LocalizationHealth(state=LocalizationHealth.HEALTHY, healthy=True)
        msg.header.stamp = node.get_clock().now().to_msg()
        health.publish(msg)

    def active(_request, reply):
        reply.current_state.id = 3
        return reply

    async def navigate(goal):
        goals.append(goal)
        if finish_nav is not None:
            await finish_nav
        if goal.is_cancel_requested:
            goal.canceled()
        else:
            goal.succeed()
        return NavigateToPose.Result()

    node.create_timer(.1, publish_health)
    node.create_service(GetState, 'bt_navigator/get_state', active)
    nav = ActionServer(node, NavigateToPose, 'navigate_to_pose', navigate,
                       cancel_callback=lambda _: CancelResponse.ACCEPT)

    def launch(package, name, *args):
        binary = Path(get_package_prefix(package)) / 'lib' / package / name
        processes.append(subprocess.Popen([
            str(binary), '--ros-args', '-r', f'__ns:={node.get_namespace()}',
            '-r', '/tf_static:=tf_static', '-r', '/tf:=tf',
            '-p', f'base_frame:={frames["base_footprint"]}',
            '-p', f'cleaning_radius:={geometry["cleaning"]["radius_m"]}', *args,
        ], start_new_session=True))

    launch('robot_coverage_planner', 'coverage_planner_node', '-r', 'map:=planner_map',
           '-p', f'robot_radius:={geometry["base"]["radius_m"]}',
           '-p', f'odom_frame:={frames["odom"]}')
    launch('robot_cleaning_manager', 'cleaning_task_manager_node',
           '-p', f'map_frame:={frames["global"]}', '-p', f'checkpoint_dir:={directory}',
           '-p', 'use_coverage_planner:=true', '-p', 'startup_timeout_s:=3')
    wait_for_action(node, tasks, events, ListCleaningEvents.Request(limit=1), 15, 'task server')
    wait(node, lambda: maps.get_subscription_count() and delayed.get_subscription_count()
         and estop.get_subscription_count() and resume.service_is_ready(), 10, 'map readers')
    maps.publish(grid)

    def result(future):
        wait(node, future.done, 8, 'service or action response')
        return future.result()

    def submit(name, target=.01):
        states = []
        # The stationary brush covers enough of this small map to finish after startup.
        task = result(tasks.send_goal_async(CleanTask.Goal(
            task_id=name, mode=CleanTask.Goal.ALL, target_coverage=target),
            feedback_callback=lambda msg: states.append(msg.feedback.state)))
        assert task.accepted
        return task, task.get_result_async(), states

    def expect_waiting(outcome, states):
        before = len(states)
        wait(node, lambda: outcome.done() or len(states) >= before + 3,
             5, 'waiting for the planner map')
        assert not outcome.done(), outcome.result()
        assert set(states) == {'WAITING_MAP'} and not goals and not samples

    def expect_timeout(name):
        started = time.monotonic()
        _, outcome, states = submit(name)
        expect_waiting(outcome, states)
        assert result(outcome).status == GoalStatus.STATUS_ABORTED
        assert time.monotonic() - started >= 3 and set(states) == {'WAITING_MAP'}
        assert not goals and not samples

    task, outcome, states = submit('cancel-wait')
    expect_waiting(outcome, states)
    assert not begin.service_is_ready() and not plan.service_is_ready()
    estop.publish(Bool(data=True))
    wait(node, lambda: states[-1] == 'PAUSED', 3, 'emergency stop')
    estop.publish(Bool(data=False))
    before = len(states)
    wait(node, lambda: len(states) >= before + 4, 3, 'pause after release')
    assert set(states[before:]) == {'PAUSED'} and not goals and not samples
    assert result(resume.call_async(Trigger.Request())).success
    wait(node, lambda: states[-1] == 'WAITING_MAP', 3, 'resume waiting for the map')
    assert result(task.cancel_goal_async()).goals_canceling
    assert result(outcome).status == GoalStatus.STATUS_CANCELED

    delayed.publish(OccupancyGrid())  # An empty placeholder must not signal readiness.
    expect_timeout('timeout')
    assert not begin.service_is_ready() and not plan.service_is_ready()

    # Same frame, dimensions and resolution, but one cell has changed.
    other = deepcopy(grid)
    other.data[0] = 100
    task, outcome, states = submit('mismatch-cancel')
    delayed.publish(other)
    wait(node, lambda: map_ids and map_ids[-1] and begin.service_is_ready()
         and plan.service_is_ready(), 10, 'planner ready on a different map')
    other_id = map_ids[-1]
    expect_waiting(outcome, states)
    assert result(task.cancel_goal_async()).goals_canceling
    assert result(outcome).status == GoalStatus.STATUS_CANCELED
    expect_timeout('mismatch-timeout')

    _, outcome, states = submit('late-map')
    expect_waiting(outcome, states)
    delayed.publish(grid)
    wait(node, lambda: map_ids[-1] and map_ids[-1] != other_id, 3, 'matching map')
    matched_id = map_ids[-1]
    grid.header.stamp = node.get_clock().now().to_msg()
    delayed.publish(grid)
    response = result(outcome)
    assert response.status == GoalStatus.STATUS_SUCCEEDED, response
    history = result(events.call_async(ListCleaningEvents.Request(task_id_filter='late-map')))
    codes = [event.code for event in history.events]
    assert codes.count('SWEEP_PLAN_REQUESTED') == codes.count('SWEEP_PLAN_READY') == 1
    assert 'ILLEGAL_STATE_TRANSITION' not in codes
    assert sum(sample.coverage == 0 for sample in samples) == 1
    assert all(sample.map_id == matched_id for sample in samples)

    # A request queued before the map changed must fail even if its pose is valid.
    start = PoseStamped(header=grid.header)
    start.pose.position.x = start.pose.position.y = .8
    start.pose.orientation.w = 1.
    for client, request in (
        (begin, BeginCoverage.Request(task_id='stale', start=start, map_id=other_id)),
        (plan, PlanCoverage.Request(start=start, map_id=other_id)),
    ):
        reply = result(client.call_async(request))
        assert not reply.success and reply.map_id == matched_id, reply

    # Only the planner sees the change. Its notification must stop the active goal.
    goals.clear()
    finish_nav = Future()
    _, outcome, _ = submit('planner-map-change', .90)
    wait(node, lambda: goals or outcome.done(), 5, 'active navigation goal')
    assert len(goals) == 1 and not outcome.done()
    delayed.publish(other)
    wait(node, lambda: goals[0].is_cancel_requested, 2, 'cancel on planner map change')
    finish_nav.set_result(None)
    assert result(outcome).status == GoalStatus.STATUS_ABORTED and len(goals) == 1
    nav.destroy()
    print('PASS: map delays and mismatches, timeout, cancellation, emergency stop, '
          'single sweep plan, stale requests and planner-only map change')


if __name__ == '__main__':
    rclpy.init()
    node = rclpy.create_node('verify_map_startup', namespace=f'/map_startup_{os.getpid()}',
                             cli_args=['--ros-args', '-r', '/tf_static:=tf_static'])
    processes = []
    with tempfile.TemporaryDirectory(prefix='sweeper-map-') as directory:
        try:
            verify(node, directory, processes)
        finally:
            for process in reversed(processes):
                stop(process)
            node.destroy_node()
            rclpy.try_shutdown()
