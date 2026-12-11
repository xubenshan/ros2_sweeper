#pragma once

namespace robot_cleaning_manager
{
constexpr bool should_retry_gap_plan_without_exclusions(
  bool gap_plan, bool already_ignoring_goal_exclusions,
  bool has_goal_exclusions) noexcept
{
  return gap_plan && !already_ignoring_goal_exclusions && has_goal_exclusions;
}
}
