// SPDX-License-Identifier: Apache-2.0
#include "robot_cleaning_manager/waypoint_batcher.hpp"

#include <cmath>
#include <stdexcept>

namespace robot_cleaning_manager
{
namespace
{
constexpr double kTau = 6.28318530718;
constexpr double kMinimumSegmentM = 0.03;

double planar_distance(
  const geometry_msgs::msg::Point & a, const geometry_msgs::msg::Point & b) noexcept
{
  return std::hypot(b.x - a.x, b.y - a.y);
}

double turn_angle_rad(
  const geometry_msgs::msg::Point & a,
  const geometry_msgs::msg::Point & b,
  const geometry_msgs::msg::Point & c) noexcept
{
  const double d1 = planar_distance(a, b);
  const double d2 = planar_distance(b, c);
  if (d1 < kMinimumSegmentM || d2 < kMinimumSegmentM) {
    return 0.0;
  }
  const double h1 = std::atan2(b.y - a.y, b.x - a.x);
  const double h2 = std::atan2(c.y - b.y, c.x - b.x);
  return std::abs(std::remainder(h2 - h1, kTau));
}
}  // namespace

WaypointBatcher::WaypointBatcher(WaypointBatchConfig config)
: config_(config)
{
  if (config_.max_poses < 1 || !std::isfinite(config_.max_length_m) ||
    config_.max_length_m <= 0.0 || !std::isfinite(config_.max_turn_rad) ||
    config_.max_turn_rad < 0.0 || !std::isfinite(config_.min_pair_separation_m) ||
    config_.min_pair_separation_m < 0.0)
  {
    throw std::invalid_argument("invalid waypoint batch configuration");
  }
}

WaypointBatch WaypointBatcher::build(
  const std::optional<geometry_msgs::msg::PoseStamped> & current_pose,
  const std::vector<geometry_msgs::msg::PoseStamped> & path,
  std::size_t start_index,
  const std::optional<geometry_msgs::msg::PoseStamped> & adjusted_first,
  const PoseValidator & can_include) const
{
  WaypointBatch batch;
  batch.start_index = start_index;
  if (start_index >= path.size()) {
    return batch;
  }
  batch.first_adjusted = adjusted_first.has_value();
  batch.poses.reserve(std::min(config_.max_poses, path.size() - start_index));
  batch.poses.push_back(adjusted_first.value_or(path[start_index]));
  if (config_.max_poses == 1) {
    return batch;
  }

  const std::string frame = batch.poses.front().header.frame_id;
  double accumulated_length = 0.0;
  if (current_pose && current_pose->header.frame_id == frame) {
    accumulated_length = planar_distance(
      current_pose->pose.position, batch.poses.front().pose.position);
  }

  for (std::size_t idx = start_index + 1;
    idx < path.size() && batch.poses.size() < config_.max_poses; ++idx)
  {
    const auto & candidate = path[idx];
    if (candidate.header.frame_id != frame) {
      break;
    }
    if (can_include && !can_include(candidate)) {
      break;
    }
    const auto & prev = batch.poses.back().pose.position;
    const auto & next = candidate.pose.position;
    const double seg = planar_distance(prev, next);
    if (accumulated_length + seg > config_.max_length_m) {
      break;
    }

    // Check turn angle at the previous waypoint (using current_pose before the first pose).
    if (batch.poses.size() >= 2) {
      const auto & prev2 = batch.poses[batch.poses.size() - 2].pose.position;
      if (turn_angle_rad(prev2, prev, next) > config_.max_turn_rad) {
        break;
      }
    } else if (current_pose && current_pose->header.frame_id == frame) {
      const auto & start_pt = current_pose->pose.position;
      if (turn_angle_rad(start_pt, prev, next) > config_.max_turn_rad) {
        break;
      }
    }

    // Prevent folding back near earlier waypoints (avoids RemovePassedGoals pruning across lanes).
    bool too_close = false;
    for (std::size_t k = 0; k + 1 < batch.poses.size(); ++k) {
      if (planar_distance(batch.poses[k].pose.position, next) < config_.min_pair_separation_m) {
        too_close = true;
        break;
      }
    }
    if (too_close) {
      break;
    }

    accumulated_length += seg;
    batch.poses.push_back(candidate);
  }
  return batch;
}
}  // namespace robot_cleaning_manager
