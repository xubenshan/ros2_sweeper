# SPDX-License-Identifier: Apache-2.0
"""Start the standalone cleaning manager used by Gazebo restart tests."""
from pathlib import Path
import subprocess
import sys
import time

from ament_index_python.packages import get_package_prefix, get_package_share_path
from robot_cleaning_interfaces.srv import ListCleaningEvents
import yaml

from run_cleaning_benchmark import stop
from verify_navigation import wait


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
