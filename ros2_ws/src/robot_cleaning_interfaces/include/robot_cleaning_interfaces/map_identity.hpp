// SPDX-License-Identifier: Apache-2.0
#pragma once

#include <cstdint>
#include <sstream>
#include <string>

#include <nav_msgs/msg/occupancy_grid.hpp>

namespace robot_cleaning_interfaces
{
// Keep the sweeper-v1 checkpoint identity stable. Republishing the same map
// with a different timestamp must not invalidate a route or saved coverage.
inline std::string map_identity(const nav_msgs::msg::OccupancyGrid & map)
{
  std::uint64_t hash = 14695981039346656037ULL;
  const auto mix = [&hash](std::uint8_t value) {
      hash = (hash ^ value) * 1099511628211ULL;
    };
  const auto & origin = map.info.origin;
  std::ostringstream geometry;
  geometry.precision(17);
  geometry << map.header.frame_id << ' ' << map.info.width << ' ' << map.info.height << ' '
           << map.info.resolution << ' ' << origin.position.x << ' ' << origin.position.y << ' '
           << origin.orientation.z << ' ' << origin.orientation.w;
  for (auto value : geometry.str()) {
    mix(static_cast<std::uint8_t>(value));
  }
  for (auto value : map.data) {
    mix(static_cast<std::uint8_t>(value));
  }
  return std::to_string(hash);
}
}  // namespace robot_cleaning_interfaces
