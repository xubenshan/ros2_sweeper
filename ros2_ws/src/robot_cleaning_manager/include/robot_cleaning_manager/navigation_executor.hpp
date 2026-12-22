// SPDX-License-Identifier: Apache-2.0
#pragma once

#include <chrono>
#include <cstddef>
#include <functional>
#include <limits>
#include <memory>
#include <optional>
#include <string>
#include <vector>

#include <geometry_msgs/msg/pose_stamped.hpp>
#include <nav2_msgs/action/navigate_through_poses.hpp>
#include <nav2_msgs/action/navigate_to_pose.hpp>
#include <lifecycle_msgs/srv/get_state.hpp>
#include <rclcpp/rclcpp.hpp>
#include <rclcpp_action/rclcpp_action.hpp>

namespace robot_cleaning_manager
{
class NavigationProgress
{
public:
  bool observe(double remaining, const geometry_msgs::msg::PoseStamped & pose);

private:
  double best_remaining_{std::numeric_limits<double>::infinity()};
  std::optional<geometry_msgs::msg::PoseStamped> anchor_;
};

class NavigationExecutor
{
public:
  using Action = nav2_msgs::action::NavigateToPose;
  using ThroughAction = nav2_msgs::action::NavigateThroughPoses;
  enum class Status {
    succeeded, rejected, failed, canceled, timed_out, no_progress, unavailable, cancel_unconfirmed
  };
  using Completion = std::function<void(Status)>;

  NavigationExecutor(rclcpp::Node & node, std::function<void()> on_motion_change);
  bool ready() const;
  bool through_poses_ready() const;
  bool busy() const {return busy_;}
  bool has_active_goal() const {return busy_ && !cancel_requested_ && (goal_ || through_goal_);}
  std::size_t batch_size() const noexcept {return batch_size_;}
  std::size_t poses_passed() const noexcept {return poses_passed_;}
  std::size_t consume_poses_passed() noexcept
  {
    const auto passed = poses_passed_;
    poses_passed_ = 0;
    return passed;
  }
  void send(
    const geometry_msgs::msg::PoseStamped & pose, Completion completion,
    const std::string & behavior_tree = {});
  void send_through_poses(
    const std::vector<geometry_msgs::msg::PoseStamped> & poses, Completion completion,
    const std::string & behavior_tree = {});
  void cancel();
  void poll(std::chrono::seconds timeout, std::chrono::seconds progress_timeout);

private:
  using Handle = rclcpp_action::ClientGoalHandle<Action>;
  using ThroughHandle = rclcpp_action::ClientGoalHandle<ThroughAction>;
  using Clock = std::chrono::steady_clock;
  void request_cancel();
  void finish(Status status);

  using GetState = lifecycle_msgs::srv::GetState;
  rclcpp_action::Client<Action>::SharedPtr client_;
  rclcpp_action::Client<ThroughAction>::SharedPtr through_client_;
  rclcpp::Client<GetState>::SharedPtr lifecycle_;
  rclcpp::Logger logger_;
  std::function<void()> on_motion_change_;
  Clock::time_point last_lifecycle_request_processed_;
  Clock::time_point last_active_;
  Handle::SharedPtr goal_;
  ThroughHandle::SharedPtr through_goal_;
  bool active_through_{false};
  std::size_t batch_size_{0};
  std::size_t poses_passed_{0};
  Completion completion_;
  std::uint64_t sequence_{0};
  bool busy_{false};
  bool cancel_requested_{false};
  Status cancel_status_{Status::canceled};
  Clock::time_point sent_at_;
  Clock::time_point last_progress_;
  Clock::time_point cancel_at_;
  NavigationProgress progress_;
};
}  // namespace robot_cleaning_manager
