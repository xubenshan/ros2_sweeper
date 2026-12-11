#!/usr/bin/env bash
set -o pipefail
cd /home/xbs/ros2_sweeper_resume_project || exit 2
OUT=results/sim-rerun-20261121-152814
source /opt/ros/jazzy/setup.bash || exit 2
export ROS_AUTOMATIC_DISCOVERY_RANGE=LOCALHOST
export PYTHONUNBUFFERED=1
run_check() {
  label=$1
  shift
  printf '%s start %s\n' "$(date -Iseconds)" "$label" >> "$OUT/progress.log"
  "$@" > "$OUT/$label.log" 2>&1
  check_rc=$?
  printf '%s finish %s rc=%s\n' "$(date -Iseconds)" "$label" "$check_rc" >> "$OUT/progress.log"
  printf '%s\t%s\n' "$label" "$check_rc" >> "$OUT/exit-codes.tsv"
  return "$check_rc"
}
run_check build colcon build --symlink-install --parallel-workers 3 --packages-up-to robot_sweeper_bringup oomwoo_gazebo oomwoo_sim_support || exit 2
source install/setup.bash || exit 2
run_check test colcon test --packages-select robot_cleaning_interfaces robot_cleaning_manager robot_coverage_planner robot_motion_safety robot_sweeper_bringup --event-handlers console_direct+
run_check test-result colcon test-result --test-result-base build --all --verbose
common=(--runs 1 --no-gui --odom-source robot_wheels --coverage-algorithm optimized --no-direct-sweep-navigation --compare-poses --collision-aware-nav --clearance-control --precise-gap-navigation --target-gap-coverage --gap-efficiency-target 0.8 --guard-gap-goals --open-floor --refine-sweep --timeout 900)
for spec in multi_room:101 narrow:105 islands:109 living_room:113 dynamic:117; do
  scenario=${spec%:*}
  domain=${spec#*:}
  extra=(--whole-map)
  if [[ "$scenario" == multi_room ]]; then extra+=(--exercise-pause); fi
  if [[ "$scenario" == dynamic ]]; then extra=(); fi
  run_check "$scenario" python3 scripts/run_cleaning_benchmark.py --scenario "$scenario" --domain "$domain" "${common[@]}" "${extra[@]}" --output "$OUT/$scenario"
done
run_check startup-direct python3 scripts/run_cleaning_benchmark.py --scenario living_room --startup-only --no-gui --direct-sweep-navigation --domain 121 --output "$OUT/startup-direct"
printf '%s completed\n' "$(date -Iseconds)" >> "$OUT/progress.log"
