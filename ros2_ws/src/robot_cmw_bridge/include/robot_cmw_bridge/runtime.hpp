// SPDX-License-Identifier: Apache-2.0
#pragma once

#include <chrono>
#include <filesystem>
#include <fstream>
#include <iostream>
#include <memory>
#include <stdexcept>
#include <string>

#include <rclcpp/rclcpp.hpp>
#include <std_msgs/msg/u_int8_multi_array.hpp>
#include <cmw/init.h>
#include <unistd.h>

#include "robot_cmw_bridge/grid.hpp"

namespace robot_cmw_bridge
{
namespace cmw = hnu::cmw;
namespace fs = std::filesystem;
using Bytes = std_msgs::msg::UInt8MultiArray;

inline uint64_t now_ns()
{
  using namespace std::chrono;
  return duration_cast<nanoseconds>(steady_clock::now().time_since_epoch()).count();
}

inline std::ofstream output(const fs::path & path)
{
  if (fs::exists(path)) {
    throw std::runtime_error("refusing to overwrite " + path.string());
  }
  std::ofstream file(path, std::ios::binary);
  file.exceptions(std::ios::failbit | std::ios::badbit);
  file.precision(17);
  return file;
}

struct Options
{
  fs::path dir;
  std::string channel;
  cmw::config::OptionalMode mode = cmw::config::MODE_DEFAULT;  // ROS reference
};

inline std::unique_ptr<cmw::Node> endpoint(const std::string & role)
{
  auto node = cmw::CreateNode("sweeper_" + role + "_" + std::to_string(getpid()));
  if (!node) {
    throw std::runtime_error("CMW node creation failed for " + role);
  }
  return node;
}

inline int run(
  int argc, char ** argv, const char * name,
  void (*spin)(const rclcpp::Node::SharedPtr &, const Options &))
{
  bool started = false;
  int result = 0;
  try {
    rclcpp::init(argc, argv);
    auto node = std::make_shared<rclcpp::Node>(name);
    const auto mode = node->declare_parameter<std::string>("mode", "zero_copy");
    const auto domain = node->get_node_base_interface()->get_context()->get_domain_id();
    Options opts;
    opts.channel = node->declare_parameter<std::string>(
      "channel", "/sweeper/domain_" + std::to_string(domain) + "/grid/" + mode);
    opts.dir = node->declare_parameter<std::string>("output_dir", "log/cmw");
    if (opts.channel.empty() || opts.dir.empty()) {
      throw std::invalid_argument("empty channel or output_dir");
    }
    fs::create_directories(opts.dir);
    if (mode != "ros2") {
      if (mode == "zero_copy") {
        opts.mode = cmw::config::SHM_ZERO_COPY;
      } else if (mode == "shm") {
        opts.mode = cmw::config::SHM;
      } else if (mode == "rtps") {
        opts.mode = cmw::config::RTPS;
      } else {
        throw std::invalid_argument("mode must be zero_copy, shm, rtps or ros2");
      }
      started = cmw::Init((opts.dir / name).c_str());
      if (!started) {
        throw std::runtime_error("CMW initialization failed, check CMW_PATH");
      }
    }
    spin(node, opts);
  } catch (const std::exception & error) {
    std::cerr << name << " failed: " << error.what() << std::endl;
    result = 1;
  }
  if (started) {
    cmw::Clear();
  }
  if (rclcpp::ok()) {
    rclcpp::shutdown();
  }
  return result;
}
}  // namespace robot_cmw_bridge
