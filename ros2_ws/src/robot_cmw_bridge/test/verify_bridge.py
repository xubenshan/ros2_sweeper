#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Verify the two-process grid bridge or benchmark it with deterministic synthetic maps."""
import argparse
from array import array
from contextlib import ExitStack
import csv
import math
import os
from pathlib import Path
import signal
import statistics
import struct
import subprocess
import tempfile
import time
from uuid import uuid4

from ament_index_python.packages import get_package_prefix
import rclpy
from rclpy.qos import DurabilityPolicy, QoSProfile
from robot_cleaning_interfaces.msg import CoverageStatus

RATE = 30
SIDE = 256
TARGET = SIDE * (SIDE - 1)  # The first row is outside the cleaning area.


def sample(index):
    cleaned = (index * 127) % TARGET
    msg = CoverageStatus(task_id='demo', map_id='floor', coverage=cleaned / TARGET,
                         path_length_m=index / 4.)
    grid = msg.covered
    grid.header.frame_id = 'map'
    grid.header.stamp.sec = 42
    grid.header.stamp.nanosec = index  # Zero identifies unmeasured discovery/warm-up frames.
    grid.info.width = grid.info.height = SIDE
    grid.info.resolution = .05
    grid.info.origin.position.x = -1.
    grid.data = array('b', b'\xff' * SIDE + b'd' * cleaned + bytes(TARGET - cleaned))
    return msg


def rows(path):
    if not path.exists():
        return []
    with path.open() as stream:
        return list(csv.DictReader(stream))


def stop(process):
    if process.poll() is None:
        process.send_signal(signal.SIGINT)
    try:
        code = process.wait(timeout=8)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait()
        raise
    if code:
        raise RuntimeError(f'{process.args[0]} exited with {code}')


def cpu_seconds(processes):
    ticks = 0
    for process in processes:
        stat = Path(f'/proc/{process.pid}/stat').read_text().split()
        ticks += int(stat[13]) + int(stat[14])
    return ticks / os.sysconf('SC_CLK_TCK')


def rss_kib(process):
    for line in Path(f'/proc/{process.pid}/status').read_text().splitlines():
        if line.startswith('VmHWM:'):
            return int(line.split()[1])
    raise RuntimeError('missing VmHWM')


def exercise(node, directory, mode, delay, capacity, count, bin_dir):
    prefix = '/bridge_' + uuid4().hex
    processes = []
    bridge, monitor, recorder = (directory / f'{name}.csv'
                                 for name in ('bridge', 'monitor', 'recorder'))

    def wait(condition, description, timeout=8):
        deadline = time.monotonic() + timeout
        while not condition():
            if any(p.poll() is not None for p in processes) or time.monotonic() >= deadline:
                raise RuntimeError(f'Failed waiting for {description} in {directory}')
            time.sleep(.005)

    def last(path):
        data = rows(path)
        return int(data[-1]['sequence']) if data else 0

    with ExitStack() as cleanup:
        qos = QoSProfile(depth=10, durability=DurabilityPolicy.TRANSIENT_LOCAL)
        publisher = node.create_publisher(CoverageStatus, prefix + '/input', qos)
        cleanup.callback(node.destroy_publisher, publisher)
        for name, options in (
                ('grid_receiver', ['-p', f'delay_ms:={delay}', '-p', f'wait_capacity:={capacity}']),
                ('grid_bridge', ['-r', f'/cleaning/coverage_status:={prefix}/input'])):
            log = cleanup.enter_context((directory / f'{name}.console.log').open('x'))
            process = subprocess.Popen([
                bin_dir / name, '--ros-args', '-p', f'mode:={mode}', '-p', f'channel:={prefix}/grid',
                '-p', f'output_dir:={directory}', *options,
            ], cwd=directory, start_new_session=True, stdout=log, stderr=subprocess.STDOUT)
            cleanup.callback(stop, process)
            processes.append(process)
            if name == 'grid_receiver' and mode == 'zero_copy':
                wait((directory / 'receiver.ready').is_file, 'both SHM subscriptions')
                # A paused task may have only its transient-local grid available.
                publisher.publish(sample(0))

        wait(publisher.get_subscription_count, 'ROS subscription')
        if mode == 'zero_copy':
            wait(lambda: last(monitor) == last(recorder) == 1, 'initial latched grid')
        # Discovery alone is insufficient. Confirm actual delivery to both consumers,
        # then start measurements just before a scheduled pause (sequence % 10 == 1).
        for attempt in range(40):
            publisher.publish(sample(0))
            time.sleep(.25)
            seq = last(bridge)
            if seq and last(monitor) == last(recorder) == seq:
                break
        else:
            raise RuntimeError(f'Both subscribers did not acknowledge warm-up in {directory}')
        while seq % 10:
            seq += 1
            publisher.publish(sample(0))
            wait(lambda: last(monitor) == last(recorder) == seq, 'warm-up')
        bad = sample(0)
        bad.covered.info.width += 1
        publisher.publish(bad)
        wait(lambda: rows(bridge)[-1]['status'] == 'invalid', 'invalid grid rejection')

        cpu = cpu_seconds(processes)
        start = time.monotonic()
        due = start
        for index in range(1, count + 1):
            msg = sample(index)
            # Never send a burst to catch up after a host scheduling stall.
            time.sleep(max(0., due - time.monotonic()))
            due = time.monotonic() + 1 / RATE
            publisher.publish(msg)
        wait(lambda: last(monitor) == last(recorder) == seq + count, 'last valid grid')
        seconds = time.monotonic() - start
        cpu = cpu_seconds(processes) - cpu
        peaks = [rss_kib(p) for p in processes]
    return seq, seconds, cpu, peaks


def check_capture(directory, base, count, delay):
    inputs = rows(directory / 'bridge.csv')
    rejected = [row for row in inputs if row['status'] == 'invalid']
    if len(rejected) != 1 or rejected[0]['sequence'] != '0':
        raise ValueError('invalid input accepted or assigned a sequence')
    sent = [row for row in inputs if int(row['source_nanosec'])]
    if len(sent) != count or any(row['status'] != 'sent' for row in sent):
        raise ValueError('bridge failed to publish all valid inputs')

    if [int(row['source_nanosec']) for row in sent] != list(range(1, count + 1)):
        raise ValueError('bridge input sequence mismatch')

    # Independently pack the expected native CMW1 frame, including every occupancy byte.
    with (directory / 'grids.bin').open('rb') as capture:
        for row in rows(directory / 'recorder.csv'):
            index = int(row['source_nanosec'])
            msg = sample(index)
            header = struct.pack(
                '=4sIIIQQ8diIiIIIff', b'CMW1', 4, 5, 3, int(row['sequence']), int(row['stamp_ns']),
                msg.path_length_m, -1., 0., 0., 0., 0., 0., 1., 42, index, 0, 0,
                SIDE, SIDE, msg.coverage, .05)
            frame = header + b'demofloormap' + msg.covered.data.tobytes()
            if capture.read(4) != struct.pack('=I', len(frame)) or capture.read(len(frame)) != frame:
                raise ValueError(f'wrong grid record at frame {index}')
        if capture.read(1):
            raise ValueError('unindexed bytes in grid file')

    queues = {row['reader']: row for row in rows(directory / 'queues.csv')}
    monitor = []
    for reader in ('recorder', 'monitor'):
        items = rows(directory / f'{reader}.csv')
        if int(queues[reader]['invalid']):
            raise ValueError(f'{reader} received a malformed frame')
        if reader == 'recorder':
            pauses = sum(int(row['sequence']) % 10 == 1 for row in items) if delay else 0
            if int(queues[reader]['pauses']) != pauses:
                raise ValueError('wrong number of recorder pauses')
        frames = [row for row in items if int(row['source_nanosec'])]
        if reader == 'monitor':
            monitor = frames
        previous = 0
        for row in frames:
            i = int(row['source_nanosec'])
            if not previous < i <= count:
                raise ValueError(f'{reader} duplicate or out-of-order frame {i}')
            previous = i
            tx = sent[i - 1]
            if (int(row['sequence']) != base + i or
                    any(row[k] != tx[k] for k in ('sequence', 'stamp_ns', 'bytes', 'source_sec',
                                                  'source_nanosec')) or
                    int(row['source_sec']) != 42 or int(row['target']) != TARGET or
                    int(row['cleaned']) != i * 127 % TARGET or
                    abs(float(row['coverage']) - i * 127 % TARGET / TARGET) > 1e-6 or
                    float(row['path_length_m']) != i / 4. or int(row['latency_ns']) < 0):
                raise ValueError(f'{reader} corrupted frame {i}')
        if len(frames) != count and (reader == 'recorder' or not delay):
            raise ValueError(f'{reader} received only {len(frames)} of {count} frames')

    gaps = [(int(b['stamp_ns']) - int(a['stamp_ns'])) / 1e6 for a, b in zip(sent, sent[1:])]
    latencies = sorted(int(row['latency_ns']) for row in monitor)
    if not latencies:
        raise ValueError('no monitor samples')
    late = sum(ns * RATE >= 10**9 for ns in latencies)
    slow = queues['recorder']
    return dict(frame_bytes=sent[0]['bytes'], emitted=count, monitor=len(monitor),
                min_gap_ms=round(min(gaps, default=0), 3), max_gap_ms=round(max(gaps, default=0), 3),
                dropped=count - len(monitor), late=late, within_period=len(monitor) - late,
                mean_us=round(sum(latencies) / len(latencies) / 1000, 3),
                p50_us=latencies[math.ceil(.50 * len(monitor)) - 1] / 1000,
                p99_us=latencies[math.ceil(.99 * len(monitor)) - 1] / 1000,
                recorded=count, blocked=slow['blocked'], timeout=slow['timeout'],
                overload=slow['overload'])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--benchmark', action='store_true')
    parser.add_argument('--count', type=int, default=180, help='frames per benchmark case')
    parser.add_argument('--repeat', type=int, default=3, help='benchmark rounds')
    parser.add_argument('--output', type=Path, help='new or empty results directory')
    parser.add_argument('--bin-dir', type=Path, help=argparse.SUPPRESS)
    args = parser.parse_args()
    bin_dir = args.bin_dir or Path(get_package_prefix('robot_cmw_bridge')) / 'lib/robot_cmw_bridge'
    if args.repeat < 1 or not 1 <= args.count <= 100000:
        parser.error('positive repeat and count between 1 and 100000 required')
    root = (args.output or Path(tempfile.mkdtemp(prefix='cmw-grid-'))).resolve()
    root.mkdir(parents=True, exist_ok=True)
    if any(root.iterdir()):
        parser.error(f'{root} is not empty')
    count, repeat = (args.count, args.repeat) if args.benchmark else (10, 1)
    normal = [(mode, 0, 8) for mode in ('ros2', 'rtps', 'shm', 'zero_copy')]
    stress = [('zero_copy', 120, capacity) for capacity in (0, 8)]
    on_time = {0: [], 8: []}
    print(f'Coverage bridge results in {root}', flush=True)
    with ExitStack() as cleanup:
        rclpy.init(args=[])
        cleanup.callback(rclpy.try_shutdown)
        node = rclpy.create_node(f'verify_bridge_{os.getpid()}')
        cleanup.callback(node.destroy_node)
        output = cleanup.enter_context((root / 'summary.csv').open('x', newline=''))
        writer = None
        for run in range(1, repeat + 1):
            for mode, delay, capacity in normal + (stress if run % 2 else stress[::-1]):
                directory = root / f'{run}-{mode}-{delay}-{capacity}'
                directory.mkdir()
                base, elapsed, cpu, peaks = exercise(
                    node, directory, mode, delay, capacity, count, bin_dir)
                metrics = check_capture(directory, base, count, delay)
                if delay:
                    on_time[capacity].append(metrics['within_period'])
                if delay and count >= 10 and int(metrics['blocked']) == 0:
                    raise ValueError('stress run did not exercise recorder backpressure')
                if delay and capacity and metrics['dropped']:
                    raise ValueError('monitor missed grids with isolated recorder')
                report = dict(run=run, mode=mode, rate_hz=RATE, delay_ms=delay,
                              wait_capacity=capacity, **metrics, elapsed_s=round(elapsed, 4),
                              cpu_pct=round(100 * cpu / elapsed, 2),
                              receiver_peak_kib=peaks[0], bridge_peak_kib=peaks[1])
                if writer is None:
                    writer = csv.DictWriter(output, fieldnames=list(report), lineterminator='\n')
                    writer.writeheader()
                writer.writerow(report)
                output.flush()
                print(report, flush=True)
    if args.benchmark and count >= 10:
        synchronous, isolated = (statistics.median(on_time[c]) for c in (0, 8))
        print(f'Median monitor frames within one period: {synchronous} -> {isolated} of {count}')
        if isolated <= synchronous:
            raise ValueError('no isolation improvement measured')


if __name__ == '__main__':
    main()
