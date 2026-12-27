#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
set -eo pipefail
cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.."

# Compare against the empty tree so shallow checkouts get the same checks as local runs.
git -c safe.directory="$PWD" diff --check "$(git hash-object -t tree /dev/null)" \
  -- .github/workflows scripts ros2_ws/src/robot_*
python3 -m flake8 --isolated --select=E9,F63,F7,F82,W191,W29,W39,E101,E111,E112,E113,E117 \
  scripts ros2_ws/src/robot_*
for script in scripts/*.sh; do
  bash -n "$script"
done

source /opt/ros/jazzy/setup.bash
export ROS_AUTOMATIC_DISCOVERY_RANGE=LOCALHOST
export ROS_DOMAIN_ID="${SWEEPER_CI_DOMAIN_ID:-93}"
export MAKEFLAGS=-j2

# Restrict discovery to avoid pulling simulation and hardware packages into the build.
ci="$PWD/log/ci"
core=(robot_cleaning_interfaces robot_cleaning_manager robot_coverage_planner
      robot_motion_safety robot_sweeper_bringup robot_cmw_bridge)
sources=(ros2_ws/src/robot_* ros2_ws/src/oomwoo_ws/oomwoo-one)
colcon --log-base "$ci/log" build --base-paths "${sources[@]}" \
  --build-base "$ci/build" --install-base "$ci/install" \
  --packages-select "${core[@]}" oomwoo_one --parallel-workers 2 --cmake-args -DBUILD_TESTING=ON
source "$ci/install/setup.bash"
colcon --log-base "$ci/log" test --base-paths "${sources[@]}" \
  --build-base "$ci/build" --install-base "$ci/install" \
  --packages-select "${core[@]}" --return-code-on-test-failure --event-handlers console_direct+
colcon test-result --test-result-base "$ci/build" --verbose
python3 -m pytest -q scripts/test_benchmark.py scripts/test_cmw_monitor.py

python3 scripts/verify_motion_safety.py
python3 scripts/verify_estop.py
python3 scripts/verify_cancel_timeout.py
python3 scripts/verify_map_startup.py
python3 scripts/verify_gap_completion.py
python3 scripts/verify_coverage_replan.py
python3 scripts/verify_coverage_replan.py --defer-blocked
python3 scripts/verify_coverage_replan.py --during-gap --local-costmap
