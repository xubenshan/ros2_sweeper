# SPDX-License-Identifier: Apache-2.0
"""Shared fixtures for standalone cleaning manager tests."""
from pathlib import Path
import struct
import subprocess
import sys
import time

from ament_index_python.packages import get_package_prefix, get_package_share_path
from rclpy.qos import DurabilityPolicy, QoSProfile
from robot_cleaning_interfaces.srv import BeginCoverage, ListCleaningEvents
from std_msgs.msg import String
import yaml

from run_cleaning_benchmark import stop
from verify_navigation import wait


def map_identity(grid):
    """Match the C++ map identity for the small grids used by mock planners."""
    origin = grid.info.origin
    # ROS serializes resolution as float32 even when Python stores it as a double.
    resolution, = struct.unpack('f', struct.pack('f', grid.info.resolution))
    geometry = (f'{grid.header.frame_id} {grid.info.width} {grid.info.height} '
                f'{resolution:.17g} {origin.position.x:.17g} {origin.position.y:.17g} '
                f'{origin.orientation.z:.17g} {origin.orientation.w:.17g}')
    value = 14695981039346656037
    for byte in geometry.encode() + bytes(grid.data):
        value = ((value ^ byte) * 1099511628211) & 0xffffffffffffffff
    return str(value)


def mock_coverage_tracker(node, grid):
    """Advertise the mock planner's map and accept initialization only for that map."""
    map_id = map_identity(grid)
    latched = QoSProfile(depth=1, durability=DurabilityPolicy.TRANSIENT_LOCAL)
    publisher = node.create_publisher(String, 'cleaning/planner_map_id', latched)
    publisher.publish(String(data=map_id))

    def begin(request, reply):
        assert request.map_id == map_id, (request.map_id, map_id)
        reply.map_id = map_id
        reply.success = True
        return reply

    node.create_service(BeginCoverage, 'cleaning/begin_coverage', begin)
    return map_id


def wait_for_action(node, action, service, request, timeout, description, process=None):
    """Confirm two-way communication using a read-only probe before sending a goal."""
    pending = None
    next_probe = 0.0

    def ready():
        nonlocal pending, next_probe
        if process is not None and process.poll() is not None:
            raise RuntimeError(f'{description} exited during startup (code {process.returncode})')
        if pending is not None and pending.done():
            if pending.result().success and action.server_is_ready():
                return True
            pending = None
        now = time.monotonic()
        if now >= next_probe and action.server_is_ready() and service.service_is_ready():
            if pending is not None:
                service.remove_pending_request(pending)
            pending = service.call_async(request)
            next_probe = now + 2.0
        return False

    wait(node, ready, timeout, description)


def start_manager(node, client, checkpoint_dir, *, use_coverage_planner):
    package = 'robot_cleaning_manager'
    binary = Path(get_package_prefix(package)) / 'lib' / package / 'cleaning_task_manager_node'
    geometry_file = get_package_share_path('oomwoo_one') / 'config' / 'robot_geometry.yaml'
    geometry = yaml.safe_load(geometry_file.read_text())
    frames = geometry['frames']
    args = [
        str(binary), '--ros-args', '-p', 'use_sim_time:=true',
        '-p', f'checkpoint_dir:={checkpoint_dir}',
        '-p', f'cleaning_radius:={geometry["cleaning"]["radius_m"]}',
        '-p', f'map_frame:={frames["global"]}',
        '-p', f'base_frame:={frames["base_footprint"]}',
    ]
    if use_coverage_planner:
        args += ['-p', 'use_coverage_planner:=true']
    else:
        # The fixed-route test pauses and cancels between individual waypoints.
        routes = get_package_share_path(package) / 'config' / 'routes.yaml'
        args += ['--params-file', str(routes), '-p', 'use_through_poses:=false']

    process = subprocess.Popen(args, start_new_session=True, stdout=sys.stderr)
    try:
        events = node.create_client(ListCleaningEvents, '/cleaning/list_events')
        try:
            wait_for_action(node, client, events, ListCleaningEvents.Request(limit=1),
                            30, 'cleaning task server', process)
        finally:
            node.destroy_client(events)
    except BaseException:
        stop(process)
        raise
    return process
