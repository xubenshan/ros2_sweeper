# SPDX-License-Identifier: Apache-2.0
"""Keep the CMW transport verdict separate from the Gazebo cleaning verdict."""
import json
import struct

import pytest

from run_cmw_monitor import verify


@pytest.fixture
def capture(tmp_path):
    run = tmp_path / 'multi_room/run-1'
    run.mkdir(parents=True)
    (run / 'result.json').write_text(json.dumps(dict(
        regression_passed=True, pause=True, resume=True, task_coverage=1., ratio=.91,
        efficiency=.79, efficiency_passed=False)))
    (run / 'coverage-grids.json').write_text(json.dumps(dict(width=2, height=1, runtime=[100, -1])))
    columns = 'sequence,stamp_ns,source_sec,source_nanosec,bytes'
    with (tmp_path / 'grids.bin').open('wb') as stream:
        samples = []
        for seq in (1, 2):
            frame = struct.pack('=4sIIIQQ8diIiIIIff', b'CMW1', 1, 1, 3, seq, seq * 10,
                                1., 0., 0., 0., 0., 0., 0., 1., 42, seq, 0, 0,
                                2, 1, 1., .05) + b'abmap\x64\xff'
            stream.write(struct.pack('=I', len(frame)) + frame)
            samples.append(f'{seq},{seq * 10},42,{seq},{len(frame)}')
    (tmp_path / 'bridge.csv').write_text(
        columns + ',status\n' + ''.join(f'{row},sent\n' for row in samples))
    for name in ('monitor', 'recorder'):
        (tmp_path / f'{name}.csv').write_text(
            columns + ',coverage,latency_ns\n' + ''.join(f'{row},1,200\n' for row in samples))
    (tmp_path / 'queues.csv').write_text(
        'reader,invalid,dropped,dequeued\nmonitor,0,0,2\nrecorder,0,0,2\n')
    return tmp_path


def test_task_and_grid_gates_are_independent(capture):
    assert verify(capture)  # Optional path efficiency does not decide coverage acceptance.
    report = capture / 'multi_room/run-1/result.json'
    result = json.loads(report.read_text())
    result.update(regression_passed=False, ratio=.898)
    report.write_text(json.dumps(result))
    assert not verify(capture)
    summary = json.loads((capture / 'bridge-summary.json').read_text())
    assert summary['bridge_passed'] and not summary['regression_passed']


@pytest.mark.parametrize('file', ['monitor.csv', 'queues.csv', 'grids.bin'])
def test_bad_delivery_fails_even_if_sweeper_passes(capture, file):
    path = capture / file
    if file == 'grids.bin':
        path.write_bytes(path.read_bytes()[:-1] + b'\x00')
    else:
        path.write_text(''.join(path.read_text().splitlines(keepends=True)[:-1]))
    with pytest.raises(RuntimeError):
        verify(capture)
