#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Attach a passive grid monitor, or run the existing multi-room Gazebo acceptance test."""
import argparse
from array import array
from contextlib import ExitStack
import csv
import json
import math
import os
from pathlib import Path
import signal
import struct
import subprocess
import tempfile
import time
from uuid import uuid4

from ament_index_python.packages import get_package_prefix

ROOT = Path(__file__).resolve().parents[1]


def stop(process):
    if process.poll() is None:
        process.send_signal(signal.SIGINT)
    try:
        status = process.wait(timeout=8)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait()
        raise
    if status:
        raise RuntimeError(f'{process.args[0]} exited with status {status}')


def simulate(folder, env):
    # A retry would increment the domain and leave the bridge on the previous one.
    command = [
        'scripts/run_cleaning_benchmark.sh', '--scenario', 'multi_room', '--whole-map',
        '--exercise-pause', '--no-gui', '--odom-source', 'robot_wheels',
        '--no-direct-sweep-navigation', '--through-poses', '--compare-poses',
        '--collision-aware-nav', '--clearance-control', '--precise-gap-navigation',
        '--target-gap-coverage', '--gap-efficiency-target', '0.8', '--guard-gap-goals',
        '--open-floor', '--refine-sweep', '--timeout', '900', '--startup-retries', '0',
        '--domain', env['ROS_DOMAIN_ID'], '--output', folder,
    ]
    # Even a failed coverage gate leaves a complete capture to check.
    return subprocess.run(command, env=env, cwd=ROOT).returncode


def verify(folder):
    def rows(name):
        with (folder / (name + '.csv')).open() as stream:
            return list(csv.DictReader(stream))

    run = folder / 'multi_room/run-1'
    result = json.loads((run / 'result.json').read_text())
    scenario_passed = all(result.get(key) for key in ('regression_passed', 'pause', 'resume'))
    tx, monitor, recorder = map(rows, ('bridge', 'monitor', 'recorder'))
    if len(tx) < 2 or any(row['status'] != 'sent' for row in tx):
        raise RuntimeError('missing or rejected input grids')
    for reader in (monitor, recorder):
        if len(reader) != len(tx):
            raise RuntimeError('incomplete grid delivery')
        for seq, (sent, received) in enumerate(zip(tx, reader), 1):
            if int(sent['sequence']) != seq or any(
                    sent[key] != received[key] for key in
                    ('sequence', 'stamp_ns', 'source_sec', 'source_nanosec', 'bytes')):
                raise RuntimeError(f'grid mismatch at sequence {seq}')
    queues = rows('queues')
    if ({q['reader'] for q in queues} != {'monitor', 'recorder'} or
            any(int(q['invalid']) or int(q['dropped']) or int(q['dequeued']) != len(tx)
                for q in queues)):
        raise RuntimeError('invalid or dropped grids')

    # The stock benchmark independently subscribes to /cleaning/covered_grid.
    grid = json.loads((run / 'coverage-grids.json').read_text())
    header = struct.Struct('=4sIIIQQ8diIiIIIff')
    with (folder / 'grids.bin').open('rb') as capture:
        for row in recorder:
            size, = struct.unpack('=I', capture.read(4))
            if size != int(row['bytes']):
                raise RuntimeError('invalid capture size')
            frame = capture.read(size)
            fields = header.unpack_from(frame)
            magic, task_len, map_len, frame_len, seq, stamp = fields[:6]
            width, height = fields[-4:-2]
            offset = header.size + task_len + map_len + frame_len
            if (magic != b'CMW1' or len(frame) != size or seq != int(row['sequence']) or
                    stamp != int(row['stamp_ns']) or offset + width * height != size):
                raise RuntimeError('invalid recorded frame')
        if capture.read(1):
            raise RuntimeError('unexpected extra frames')
    if ((width, height) != (grid['width'], grid['height']) or
            frame[offset:] != array('b', grid['runtime']).tobytes()):
        raise RuntimeError('CMW and ROS final grids differ')

    latency = sorted(int(row['latency_ns']) for row in monitor)
    summary = dict(frames=len(tx), recorded=len(recorder), monitored=len(monitor),
                   final_grid_matches_ros=True, grid_cells=len(grid['runtime']),
                   monitor_p99_us=latency[math.ceil(.99 * len(latency)) - 1] / 1000,
                   last_grid_coverage=float(monitor[-1]['coverage']),
                   task_coverage=result['task_coverage'], truth_coverage=result['ratio'],
                   path_efficiency=result['efficiency'], efficiency_passed=result['efficiency_passed'],
                   bridge_passed=True, regression_passed=scenario_passed)
    (folder / 'bridge-summary.json').write_text(json.dumps(summary, indent=2) + '\n')
    print(summary)
    return scenario_passed


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--verify', action='store_true', help='start and check a new Gazebo run')
    parser.add_argument('--domain', type=int, help='ROS domain, defaults to current or 86 for --verify')
    args = parser.parse_args()
    domain = args.domain
    if domain is None:
        domain = 86 if args.verify else int(os.getenv('ROS_DOMAIN_ID', '0'))
    env = dict(os.environ, ROS_DOMAIN_ID=str(domain))
    binaries = Path(get_package_prefix('robot_cmw_bridge')) / 'lib/robot_cmw_bridge'
    if not (binaries / 'grid_bridge').is_file() or not env.get('CMW_PATH'):
        parser.error('build with CMW_SOURCE_DIR and export CMW_PATH first')
    env['CMW_PATH'] = str(Path(env['CMW_PATH']).resolve())
    if not (Path(env['CMW_PATH']) / 'conf/cmw.pb.conf').is_file():
        parser.error('CMW_PATH must contain conf/cmw.pb.conf')
    (ROOT / 'log').mkdir(exist_ok=True)
    folder = Path(tempfile.mkdtemp(dir=ROOT / 'log', prefix='cmw-monitor.'))
    print(f'ROS domain {domain}, results in {folder}', flush=True)
    if args.verify:
        for key in ('HOME', 'TMPDIR'):
            path = folder / key.lower()
            path.mkdir()
            env[key] = str(path)
        env['ROS_AUTOMATIC_DISCOVERY_RANGE'] = 'LOCALHOST'

    with ExitStack() as cleanup:
        processes = []
        channel = '/sweeper/grid_' + uuid4().hex
        for name in ('grid_receiver', 'grid_bridge'):
            log = None
            if args.verify:
                log = cleanup.enter_context((folder / f'{name}.console.log').open('x'))
            process = subprocess.Popen([
                binaries / name, '--ros-args', '-p', f'output_dir:={folder}', '-p', f'channel:={channel}',
            ], cwd=folder, env=env, start_new_session=True, stdout=log, stderr=subprocess.STDOUT)
            cleanup.callback(stop, process)
            processes.append(process)
            if name == 'grid_receiver':
                deadline = time.monotonic() + 10
                while not (folder / 'receiver.ready').is_file():
                    if process.poll() is not None or time.monotonic() >= deadline:
                        raise RuntimeError('CMW receiver failed to become ready')
                    time.sleep(.02)
        if args.verify:
            status = simulate(folder, env)
        else:
            try:
                while all(p.poll() is None for p in processes):
                    time.sleep(.25)
            except KeyboardInterrupt:
                pass
    if args.verify:
        if not (folder / 'multi_room/run-1/coverage-grids.json').is_file():
            raise SystemExit(f'No Gazebo reference grids. See {folder}')
        if not verify(folder) or status:
            raise SystemExit(f'Grid checks passed but sweeper regression failed. See {folder}')


if __name__ == '__main__':
    main()
