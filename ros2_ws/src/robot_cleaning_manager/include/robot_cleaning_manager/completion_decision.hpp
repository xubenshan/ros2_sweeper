// SPDX-License-Identifier: Apache-2.0
#pragma once

#include <algorithm>
#include <string>

namespace robot_cleaning_manager
{
enum class GapStatus {available, pass_limit, no_reachable_goals};

struct CompletionDecision
{
  bool finish{false};
  bool success{false};
  std::string reason;
};

inline CompletionDecision decide_completion(
  double coverage, double target, double margin, GapStatus gaps = GapStatus::available)
{
  // The extra margin is optional once there is no more floor we can reach.
  if (gaps == GapStatus::no_reachable_goals) {
    const bool reached = coverage >= target;
    return {true, reached, reached ?
      "Coverage target reached; no reachable gap-fill waypoints" :
      "Coverage target not reached; no reachable gap-fill waypoints"};
  }
  if (coverage >= std::min(1.0, target + margin)) {
    return {true, true, "Coverage target reached with completion margin"};
  }
  if (gaps == GapStatus::available) {
    return {};
  }
  if (coverage >= target) {
    return {true, true,
      "Coverage target reached; completion margin not reached within gap-fill limit"};
  }
  return {true, false, "Coverage target not reached; gap-fill limit exhausted"};
}
}  // namespace robot_cleaning_manager
