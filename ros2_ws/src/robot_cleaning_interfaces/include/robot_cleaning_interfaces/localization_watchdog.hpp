// SPDX-License-Identifier: Apache-2.0
#pragma once

#include <chrono>
#include <optional>

#include <robot_cleaning_interfaces/msg/localization_health.hpp>

namespace robot_cleaning_interfaces
{
// Both consumers of the 10 Hz health stream use monotonic receipt times.
// An explicit LOST already has recovery hysteresis in the monitor. Only a
// break or restart of the stream needs a stability window at the receiver.
class LocalizationWatchdog
{
public:
  using Clock = std::chrono::steady_clock;
  using TimePoint = Clock::time_point;

  bool ready(TimePoint now = Clock::now()) const
  {
    return operational_ && !interrupted(now);
  }

  bool interrupted(TimePoint now = Clock::now()) const
  {
    return recovering_ || expired(now);
  }

  void observe(const msg::LocalizationHealth & health, TimePoint now = Clock::now())
  {
    // Detect gaps even if this callback runs before the next timer tick.
    // A fast restart may publish UNKNOWN before the one-second timeout.
    const bool restarted = operational_ && !health.healthy &&
      health.state != msg::LocalizationHealth::LOST;
    if (expired(now) || restarted) {
      recovering_ = true;
      stable_since_.reset();
    }
    last_received_ = now;
    operational_ = health.healthy;
    if (!recovering_) {
      return;
    }
    if (!health.healthy || health.state != msg::LocalizationHealth::HEALTHY) {
      stable_since_.reset();
    } else if (!stable_since_) {
      stable_since_ = now;
    } else if (now - *stable_since_ >= std::chrono::seconds(2)) {
      recovering_ = false;
      stable_since_.reset();
    }
  }

private:
  bool expired(TimePoint now) const
  {
    return last_received_ && now - *last_received_ >= std::chrono::seconds(1);
  }

  std::optional<TimePoint> last_received_;
  std::optional<TimePoint> stable_since_;
  bool operational_{false};
  bool recovering_{false};
};
}  // namespace robot_cleaning_interfaces
