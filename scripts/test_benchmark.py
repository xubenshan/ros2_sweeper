# SPDX-License-Identifier: Apache-2.0
"""Test the benchmark selection and verdicts without starting a ROS graph."""
import csv
import json
import sys

import pytest

import run_cleaning_benchmark as benchmark
from run_cleaning_benchmark import evaluate_run, scenario_scopes


def evaluate(**changes):
    report = dict(task_scope='all', success=True, action_status=4, measurement_valid=True,
                  timed_out=False, task_coverage=.91, requested_coverage=.90,
                  ratio=.90, efficiency=.80)
    report.update(changes)
    return evaluate_run(report)


def test_scenario_scopes():
    layouts = dict(multi_room=True, islands=True, narrow=True)
    expected = dict(layouts, living_room=True, dynamic=False)
    assert scenario_scopes('all', False) == expected
    assert scenario_scopes('all', True) == dict(expected, dynamic=True)
    assert scenario_scopes('layouts', False) == layouts
    assert scenario_scopes('living_room', False) == {'living_room': True}
    assert scenario_scopes('dynamic', False) == {'dynamic': False}
    assert scenario_scopes('multi_room', True) == {'multi_room': True}


@pytest.mark.parametrize('option,value', [
    ('--gap-failure-replan-threshold', '-1'),
    ('--gap-failure-replan-threshold', '1.5'),
    ('--coverage-completion-margin', '-0.001'),
    ('--coverage-completion-margin', '0.101'),
    ('--coverage-completion-margin', 'nan'),
    ('--coverage-completion-margin', 'inf'),
    ('--gap-progress-timeout', '0'),
    ('--gap-retries', '-1'),
])
def test_invalid_gap_settings_rejected_before_launch(monkeypatch, tmp_path, option, value):
    monkeypatch.setattr(sys, 'argv', ['benchmark', '--output', str(tmp_path), option, value])
    monkeypatch.setattr(benchmark, 'run', lambda *args: pytest.fail('Invalid settings reached run'))
    with pytest.raises(SystemExit) as status:
        benchmark.main()
    assert status.value.code == 2


def launch_settings(monkeypatch, tmp_path, *options):
    settings = {}

    def capture(scenario, args, folder, domain, whole_map, revision):
        command = benchmark.build_launch_args(scenario, args, folder, whole_map)
        settings.update(arg.split(':=', 1) for arg in command)
        return dict(scenario=scenario, task_scope='all', nav_ready=True, success=True)

    monkeypatch.setattr(sys, 'argv', [
        'benchmark', '--startup-only', '--output', str(tmp_path), *options])
    monkeypatch.setattr(benchmark, 'run', capture)
    monkeypatch.setattr(benchmark, 'source_revision', lambda: dict(commit='test', dirty=False))
    with pytest.raises(SystemExit) as status:
        benchmark.main()
    assert status.value.code == 0
    return settings


def test_default_gap_settings_reach_launch(monkeypatch, tmp_path):
    settings = launch_settings(monkeypatch, tmp_path)
    assert settings['gap_failure_replan_threshold'] == '2'
    assert settings['gap_progress_timeout_s'] == '15'
    assert settings['gap_navigation_retries'] == '0'
    assert 0 < float(settings['coverage_completion_margin']) <= .10
    assert float(settings['coverage_target']) == .90


@pytest.mark.parametrize('threshold,margin', [(0, 0.), (1, .025), (4, .10)])
def test_gap_overrides_keep_truth_target_separate(monkeypatch, tmp_path, threshold, margin):
    settings = launch_settings(
        monkeypatch, tmp_path, '--target', '.95', '--gap-retries', '3',
        '--gap-progress-timeout', '7', '--gap-failure-replan-threshold', str(threshold),
        '--coverage-completion-margin', str(margin))
    assert settings['gap_failure_replan_threshold'] == str(threshold)
    assert settings['gap_progress_timeout_s'] == '7'
    assert settings['gap_navigation_retries'] == '3'
    assert float(settings['coverage_completion_margin']) == margin
    assert float(settings['coverage_target']) == .95


def test_action_success_can_miss_truth_target():
    # Historical multi_room run from acceptance-2026-11-12/static-3x.
    result = evaluate(task_coverage=.9051428437, ratio=.8931428790)
    assert result['action_passed'] and result['efficiency_passed']
    assert not result['truth_coverage_passed'] and not result['coverage_passed']
    assert not result['regression_passed'] and not result['performance_passed']


def test_target_and_efficiency_are_separate_inclusive_thresholds():
    assert evaluate()['performance_passed']
    assert evaluate(ratio=.8999999761581421)['coverage_passed']  # float32 representation of 0.9
    assert not evaluate(requested_coverage=.95)['regression_passed']
    assert evaluate(requested_coverage=.85, ratio=.85)['regression_passed']
    result = evaluate(requested_coverage=.95, task_coverage=.96, ratio=.95, efficiency=.799)
    assert result['regression_passed'] and result['truth_coverage_passed']
    assert not result['efficiency_passed'] and not result['performance_passed']


def test_regions_use_only_task_coverage_for_the_requested_area():
    result = evaluate(task_scope='regions', ratio=.4691, task_coverage=.90)
    assert result['truth_coverage_passed'] is None and result['efficiency_passed'] is None
    assert result['coverage_passed'] and result['regression_passed']
    assert not evaluate(task_scope='regions', ratio=.99, task_coverage=.899)['regression_passed']
    assert not evaluate(task_scope='regions', measurement_valid=False)['regression_passed']


@pytest.mark.parametrize('failure', [
    dict(success=False, error='Pause/resume scenario did not complete'),
    dict(action_status=6), dict(measurement_valid=False), dict(timed_out=True),
])
def test_unsuccessful_run_cannot_pass(failure):
    result = evaluate(**failure)
    assert not result['regression_passed'] and not result['performance_passed']


def test_startup_failure_without_metrics():
    result = evaluate_run(dict(task_scope='all', success=False, requested_coverage=.90,
                               measurement_valid=False, error='Nav2 not ready'))
    assert not result['action_passed'] and not result['coverage_passed']
    assert not result['regression_passed'] and not result['performance_passed']


@pytest.mark.parametrize('startup_only', [False, True])
def test_all_scenarios_exit_and_summary(monkeypatch, tmp_path, startup_only):
    def fake_run(scenario, args, folder, domain, whole_map, revision):
        report = dict(scenario=scenario, domain=domain, task_scope='all' if whole_map else 'regions',
                      requested_coverage=args.target, nav_ready=True, success=True, **revision)
        if not args.startup_only:
            # A single low truth reading must fail the suite, even if the mean meets target.
            missed = scenario == 'islands' and folder.name == 'run-2'
            report.update(action_status=4, measurement_valid=True, timed_out=False,
                          task_coverage=.92, ratio=.89 if missed else (.93 if whole_map else .47),
                          efficiency=.75)
            report.update(evaluate_run(report))
        return report

    argv = ['benchmark', '--scenario', 'all', '--runs', '2', '--output', str(tmp_path)]
    if startup_only:
        argv.append('--startup-only')
    monkeypatch.setattr(sys, 'argv', argv)
    monkeypatch.setattr(benchmark, 'run', fake_run)
    monkeypatch.setattr(benchmark, 'source_revision', lambda: dict(commit='test', dirty=False))
    with pytest.raises(SystemExit) as exit_status:
        benchmark.main()
    assert exit_status.value.code == (0 if startup_only else 1)
    summary = json.loads((tmp_path / 'summary.json').read_text())
    assert len(summary) == 5
    for name, entry in summary.items():
        assert entry['task_scope'] == ('regions' if name == 'dynamic' else 'all')
        assert entry['gate'] == ('success' if startup_only else 'regression_passed')
        assert entry['runs'] == 2
        assert entry['passed'] == (1 if name == 'islands' and not startup_only else 2)
    with (tmp_path / 'summary.csv').open() as stream:
        rows = list(csv.DictReader(stream))
    assert len(rows) == 10 and all(row['commit'] == 'test' for row in rows)
