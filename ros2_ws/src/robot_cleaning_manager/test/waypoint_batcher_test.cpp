// SPDX-License-Identifier: Apache-2.0
#include "robot_cleaning_manager/waypoint_batcher.hpp"

#include <gtest/gtest.h>

using robot_cleaning_manager::WaypointBatchConfig;
using robot_cleaning_manager::WaypointBatcher;

namespace
{
geometry_msgs::msg::PoseStamped pose(double x, double y, const std::string & frame = "map")
{
  geometry_msgs::msg::PoseStamped result;
  result.header.frame_id = frame;
  result.pose.position.x = x;
  result.pose.position.y = y;
  result.pose.orientation.w = 1.0;
  return result;
}
}  // namespace

TEST(WaypointBatcher, BatchesCollinearSweepLaneAndStopsBeforeSharpTurn)
{
  const std::vector<geometry_msgs::msg::PoseStamped> path{
    pose(0.4, 0.0),
    pose(0.8, 0.0),
    pose(1.2, 0.0),
    pose(1.6, 0.0),
    pose(1.6, 0.36),  // 90 deg turn onto next lane
    pose(1.2, 0.36),
  };
  WaypointBatcher batcher;
  const auto batch = batcher.build(pose(0.0, 0.0), path, 0, std::nullopt);
  ASSERT_EQ(batch.poses.size(), 4u);
  EXPECT_DOUBLE_EQ(batch.poses.front().pose.position.x, 0.4);
  EXPECT_DOUBLE_EQ(batch.poses.back().pose.position.x, 1.6);
  EXPECT_DOUBLE_EQ(batch.poses.back().pose.position.y, 0.0);

  // Starting from the lane end, the 90 deg corner step stays a single pose so
  // the robot enters the next lane cleanly before batching the return strip.
  const auto corner = batcher.build(pose(1.6, 0.0), path, 4, std::nullopt);
  ASSERT_EQ(corner.poses.size(), 1u);
  EXPECT_DOUBLE_EQ(corner.poses.front().pose.position.y, 0.36);
}

TEST(WaypointBatcher, RespectsLengthValidatorAndAdjustedFirstPose)
{
  const std::vector<geometry_msgs::msg::PoseStamped> path{
    pose(0.4, 0.0),
    pose(0.8, 0.0),
    pose(1.2, 0.0),
    pose(1.6, 0.0),
  };
  WaypointBatchConfig config;
  config.max_length_m = 1.3;
  WaypointBatcher batcher(config);
  const auto adjusted = pose(0.42, 0.02);
  const auto batch = batcher.build(
    pose(0.0, 0.0), path, 0, adjusted,
    [](const geometry_msgs::msg::PoseStamped & p) {return p.pose.position.x < 1.1;});
  ASSERT_EQ(batch.poses.size(), 2u);
  EXPECT_TRUE(batch.first_adjusted);
  EXPECT_DOUBLE_EQ(batch.poses[0].pose.position.x, 0.42);
  EXPECT_DOUBLE_EQ(batch.poses[1].pose.position.x, 0.8);
}

TEST(WaypointBatcher, RejectsInvalidConfiguration)
{
  WaypointBatchConfig invalid;
  invalid.max_poses = 0;
  EXPECT_THROW(WaypointBatcher{invalid}, std::invalid_argument);
}
