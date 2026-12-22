// SPDX-License-Identifier: Apache-2.0
#include "robot_cleaning_manager/planning_request.hpp"

#include <gtest/gtest.h>
#include <robot_cleaning_interfaces/map_identity.hpp>

using robot_cleaning_manager::PlanningRequestBuilder;
using robot_cleaning_manager::PlanningRequestContext;
using robot_cleaning_manager::PlanningRequestOptions;

namespace
{
nav_msgs::msg::OccupancyGrid grid()
{
  nav_msgs::msg::OccupancyGrid result;
  result.info.width = 10;
  result.info.height = 10;
  result.info.resolution = 0.05F;
  result.data.assign(100, 0);
  return result;
}
}  // namespace

TEST(MapIdentity, PreservesCheckpointsAndIgnoresTimestamps)
{
  using robot_cleaning_interfaces::map_identity;
  auto map = grid();
  map.header.frame_id = "map";
  map.info.width = map.info.height = 2;
  map.info.resolution = 0.5F;
  map.info.origin.orientation.w = 1.0;
  map.data = {0, -1, 100, 0};
  const auto id = map_identity(map);
  EXPECT_EQ(id, "6762350154724132582");  // sweeper-v1
  map.header.stamp.sec = 123;
  map.info.map_load_time.sec = 234;
  EXPECT_EQ(map_identity(map), id);
  map.data[0] = 100;
  EXPECT_NE(map_identity(map), id);
  map.data[0] = 0;
  map.info.origin.position.x = 1.0;
  EXPECT_NE(map_identity(map), id);
}

TEST(PlanningRequest, PreservesSweepInputsWithoutGapBudget)
{
  PlanningRequestBuilder builder({0.20, 0.80, 0.50});
  PlanningRequestContext context;
  context.map_id = "expected-map";
  context.regions = {"room"};
  context.covered = grid();
  context.failure_exclusions.resize(1);
  const auto request = builder.build(context);
  EXPECT_FALSE(request.gap_fill);
  EXPECT_EQ(request.map_id, context.map_id);
  EXPECT_EQ(request.regions, context.regions);
  EXPECT_EQ(request.excluded.size(), 1U);
  EXPECT_DOUBLE_EQ(request.distance_budget_m, 0.0);
}

TEST(PlanningRequest, ComputesGapBudgetFromTargetAreaAndDistance)
{
  PlanningRequestBuilder builder({0.20, 0.80, 0.50});
  PlanningRequestContext context;
  context.gap_fill = true;
  context.covered = grid();
  context.distance_traveled_m = 0.10;
  const auto request = builder.build(context);
  // 100 * 0.05^2 / 0.40 = 0.625 m ideal; / 0.8 - 0.1 = 0.68125 m.
  EXPECT_NEAR(request.distance_budget_m, 0.68125, 1e-6);
}

TEST(PlanningRequest, AppliesMinimumBudgetAndAvoidsPreviouslyDeferredGoals)
{
  PlanningRequestBuilder builder({0.20, 0.80, 0.50});
  PlanningRequestContext context;
  context.gap_fill = true;
  context.covered = grid();
  context.distance_traveled_m = 5.0;
  context.deferred_gap_goals.resize(2);
  const auto request = builder.build(context);
  EXPECT_DOUBLE_EQ(request.distance_budget_m, 0.50);
  EXPECT_EQ(request.excluded.size(), 2U);
}

TEST(PlanningRequest, CanRetryWithoutNavigationFailureAndDeferredGoalExclusions)
{
  PlanningRequestBuilder builder({0.20, 0.0, 0.50});
  PlanningRequestContext context;
  context.gap_fill = true;
  context.failure_exclusions.resize(3);
  context.deferred_gap_goals.resize(2);
  context.ignore_goal_exclusions = true;
  const auto request = builder.build(context);
  EXPECT_TRUE(request.excluded.empty());
}
