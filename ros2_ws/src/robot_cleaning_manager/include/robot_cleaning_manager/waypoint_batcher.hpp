// SPDX-License-Identifier: Apache-2.0
#pragma once

#include <cstddef>
#include <functional>
#include <optional>
#include <vector>

#include <geometry_msgs/msg/pose_stamped.hpp>

namespace robot_cleaning_manager
{
struct WaypointBatchConfig
{
  std::size_t max_poses{8};
  double max_length_m{3.2};
  // Stop a batch before sharp turns so RPP glides along sweep rows without
  // cutting U-turns or letting RemovePassedGoals prune a turnaround apex.
  double max_turn_rad{0.7853981633974483};  // 45 deg
  double min_pair_separation_m{0.26};
};

struct WaypointBatch
{
  std::vector<geometry_msgs::msg::PoseStamped> poses;
  std::size_t start_index{0};
  bool first_adjusted{false};
};

class WaypointBatcher
{
public:
  using PoseValidator = std::function<bool(const geometry_msgs::msg::PoseStamped &)>;

  explicit WaypointBatcher(WaypointBatchConfig config = {});

  WaypointBatch build(
    const std::optional<geometry_msgs::msg::PoseStamped> & current_pose,
    const std::vector<geometry_msgs::msg::PoseStamped> & path,
    std::size_t start_index,
    const std::optional<geometry_msgs::msg::PoseStamped> & adjusted_first,
    const PoseValidator & can_include = {}) const;

  const WaypointBatchConfig & config() const noexcept {return config_;}

private:
  WaypointBatchConfig config_;
};
}  // namespace robot_cleaning_manager
