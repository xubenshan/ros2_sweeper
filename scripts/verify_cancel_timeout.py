#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Verify motion stops before a rejected Nav2 cancel times out, on pause and map change."""
import json
import os
from pathlib import Path
import subprocess
import tempfile
import time

from action_msgs.msg import GoalStatus
from ament_index_python.packages import get_package_prefix, get_package_share_path
from geometry_msgs.msg import Twist
from lifecycle_msgs.srv import GetState
from nav2_msgs.action import NavigateToPose
from nav_msgs.msg import OccupancyGrid
import rclpy
from rclpy.action import ActionClient, ActionServer, CancelResponse
from rclpy.qos import DurabilityPolicy, QoSProfile
from robot_cleaning_interfaces.action import CleanTask
from robot_cleaning_interfaces.msg import LocalizationHealth
from robot_cleaning_interfaces.srv import ListCleaningEvents
from std_srvs.srv import Trigger
import yaml

from run_cleaning_benchmark import stop
from verification_manager import wait_for_action
from verify_navigation import wait


def main():
    rclpy.init()
    namespace = f'/cancel_test_{os.getpid()}'
    node = rclpy.create_node('nav_cancel_timeout_test', namespace=namespace)
    reached = []
    cancel_requests = []
    outputs = []

    def navigator_state(_request, reply):
        reply.current_state.id = 3
        reply.current_state.label = 'active'
        return reply

    def reject_cancel(_goal):
        cancel_requests.append(time.monotonic())
        return CancelResponse.REJECT

    service = node.create_service(GetState, 'bt_navigator/get_state', navigator_state)
    server = ActionServer(
        node, NavigateToPose, 'navigate_to_pose', execute_callback=lambda _: None,
        handle_accepted_callback=reached.append, cancel_callback=reject_cancel)
    latched = QoSProfile(depth=1, durability=DurabilityPolicy.TRANSIENT_LOCAL)
    map_publisher = node.create_publisher(OccupancyGrid, 'map', latched)
    grid = OccupancyGrid()
    grid.header.frame_id = 'map'
    grid.info.width = grid.info.height = 10
    grid.info.resolution = .1
    grid.info.origin.orientation.w = 1.0
    grid.data = [0] * 100
    map_publisher.publish(grid)
    health_publisher = node.create_publisher(
        LocalizationHealth, 'cleaning/localization_health', latched)
    health = LocalizationHealth(state=LocalizationHealth.HEALTHY, healthy=True)
    health.header.frame_id = 'map'
    health.reason = 'Controlled cancel-race test localization'

    def publish_health():
        health.header.stamp = node.get_clock().now().to_msg()
        health_publisher.publish(health)

    node.create_timer(.1, publish_health)
    # Keep driving throughout the rejected cancel so the velocity watchdog cannot mask a bug.
    nav = node.create_publisher(Twist, 'fake_nav', 10)
    command = Twist()
    command.linear.x = .1
    node.create_timer(.05, lambda: nav.publish(command))
    node.create_subscription(Twist, 'test_output', lambda msg: outputs.append(
        (time.monotonic(), msg.linear.x, msg.angular.z)), 10)
    tasks = ActionClient(node, CleanTask, 'cleaning/task')
    pause = node.create_client(Trigger, 'cleaning/pause')
    resume = node.create_client(Trigger, 'cleaning/resume')
    events = node.create_client(ListCleaningEvents, 'cleaning/list_events')

    def exercise(task_id, change_map):
        before = len(reached)
        cancels = len(cancel_requests)
        sent = tasks.send_goal_async(CleanTask.Goal(
            task_id=task_id, mode=CleanTask.Goal.REGIONS, regions=['north_west']))
        wait(node, sent.done, 15, 'task acceptance')
        task = sent.result()
        assert task.accepted
        outcome = task.get_result_async()
        wait(node, lambda: outcome.done() or (
            len(reached) > before and outputs and outputs[-1][1] > .05),
            25, 'Nav2 goal and nonzero arbiter output')
        assert not outcome.done(), outcome.result()
        outputs.clear()
        started = time.monotonic()
        if change_map:
            grid.data[0] = 100
            map_publisher.publish(grid)
            reason = 'Map changed during task'
        else:
            paused = pause.call_async(Trigger.Request())
            wait(node, paused.done, 5, 'pause request')
            assert paused.result().success
            reason = 'Nav2 did not acknowledge cancel; motion authority revoked'
        wait(node, lambda: len(cancel_requests) > cancels, 5, 'Nav2 cancel request')
        if not change_map:
            resumed = resume.call_async(Trigger.Request())
            wait(node, resumed.done, 5, 'early resume request')
            assert not resumed.result().success
        wait(node, outcome.done, 12, 'bounded cancel failure')
        finished = time.monotonic()
        response = outcome.result()
        assert response.status == GoalStatus.STATUS_ABORTED, response
        assert response.result.reason == reason, response
        wait(node, lambda: outputs and outputs[-1][0] >= finished, 1, 'output after abort')
        stopped = next((i for i, (_, x, z) in enumerate(outputs) if x == z == 0.0), None)
        assert stopped is not None, 'no stop command'
        latency = outputs[stopped][0] - started
        assert latency <= .2, (task_id, 'late stop', latency)
        assert all(x == z == 0.0 for _, x, z in outputs[stopped:]), 'motion resumed during cancel'
        assert len(reached) == before + 1
        history = events.call_async(ListCleaningEvents.Request(task_id_filter=task_id))
        wait(node, history.done, 5, 'task events')
        assert history.result().success and any(e.state == 'STOPPING' for e in history.result().events)
        assert not any(e.code == 'ILLEGAL_STATE_TRANSITION' for e in history.result().events)
        return {'action_status': response.status, 'reason': reason, 'time_to_zero_s': latency,
                'failure_after_s': finished - started, 'navigation_goals': len(reached) - before}

    package = 'robot_cleaning_manager'
    binary = Path(get_package_prefix(package)) / 'lib' / package / 'cleaning_task_manager_node'
    config = get_package_share_path(package) / 'config' / 'routes.yaml'
    arbiter = Path(get_package_prefix('robot_motion_safety')) / 'lib/robot_motion_safety/cmd_vel_arbiter'
    process = safety = None
    try:
        with tempfile.TemporaryDirectory(prefix='sweeper-cancel-') as directory:
            geometry = yaml.safe_load((
                get_package_share_path('oomwoo_one') / 'config' / 'robot_geometry.yaml'
            ).read_text())
            frames = geometry['frames']
            routes = Path(directory) / 'routes.yaml'
            routes.write_text(yaml.safe_dump({namespace: yaml.safe_load(config.read_text())}))
            safety = subprocess.Popen([
                str(arbiter), '--ros-args', '-r', f'__ns:={namespace}',
                '-r', 'motion/nav:=fake_nav', '-r', 'cmd_vel:=test_output',
            ], start_new_session=True)
            process = subprocess.Popen([
                str(binary), '--ros-args', '-r', f'__ns:={namespace}', '--params-file', str(routes),
                '-p', f'checkpoint_dir:={directory}',
                '-p', f'cleaning_radius:={geometry["cleaning"]["radius_m"]}',
                '-p', f'map_frame:={frames["global"]}',
                '-p', f'base_frame:={frames["base_footprint"]}',
            ], start_new_session=True)
            wait_for_action(node, tasks, events, ListCleaningEvents.Request(limit=1),
                            20, 'task server', process)
            report = {'pause': exercise('cancel-fault', False),
                      'map_change': exercise('map-fault', True)}
            print(json.dumps(report, indent=2))
    finally:
        stop(process)
        stop(safety)
        server.destroy()
        node.destroy_service(service)
        node.destroy_node()
        rclpy.try_shutdown()


if __name__ == '__main__':
    main()
