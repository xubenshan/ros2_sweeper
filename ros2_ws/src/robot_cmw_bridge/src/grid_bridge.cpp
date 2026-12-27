// SPDX-License-Identifier: Apache-2.0
#include "robot_cmw_bridge/runtime.hpp"

namespace robot_cmw_bridge
{
// All transports use exactly the same bytes. The start timestamp includes validation,
// conversion and any time spent acquiring a writable block.
class Publisher
{
public:
  Publisher(const rclcpp::Node::SharedPtr & node, const Options & opts)
  {
    if (opts.mode == cmw::config::MODE_DEFAULT) {
      reference_ = node->create_publisher<Bytes>(opts.channel, 10);
      return;
    }
    source_ = endpoint("bridge");
    if (opts.mode == cmw::config::SHM_ZERO_COPY) {
      loaned_ = source_->CreateZeroCopyPublisher(opts.channel);
    } else {
      regular_ = source_->CreatePublisher<std::string>(opts.channel, opts.mode);
    }
    if (!loaned_ && !regular_) {
      throw std::runtime_error("CMW publisher creation failed");
    }
  }

  bool send(const Status & msg, uint64_t seq, uint64_t stamp, size_t bytes)
  {
    if (loaned_) {
      auto block = loaned_->Loan(bytes);
      if (!block) {
        return false;
      }
      encode(msg, seq, stamp, block.data(), block.size());
      return loaned_->Publish(std::move(block));
    }
    if (regular_) {
      auto frame = std::make_shared<std::string>(bytes, '\0');
      encode(msg, seq, stamp, reinterpret_cast<uint8_t *>(frame->data()), bytes);
      return regular_->Publish(frame);
    }
    auto frame = std::make_unique<Bytes>();
    frame->data.resize(bytes);
    encode(msg, seq, stamp, frame->data.data(), bytes);
    reference_->publish(std::move(frame));
    return true;
  }

private:
  std::unique_ptr<cmw::Node> source_;
  std::shared_ptr<cmw::ZeroCopyPublisher> loaned_;
  std::shared_ptr<cmw::Publisher<std::string>> regular_;
  rclcpp::Publisher<Bytes>::SharedPtr reference_;
};

void bridge(const rclcpp::Node::SharedPtr & node, const Options & opts)
{
  auto log = output(opts.dir / "bridge.csv");
  log << "sequence,stamp_ns,source_sec,source_nanosec,bytes,status" << std::endl;
  Publisher publisher(node, opts);
  uint64_t sequence = 0;
  auto input = node->create_subscription<Status>(
    "/cleaning/coverage_status", rclcpp::QoS(10).reliable().transient_local(),
    [&](const Status & msg) {
      const auto start = now_ns();
      const auto & source = msg.covered.header.stamp;
      size_t bytes = 0;
      uint64_t id = 0;
      const char * status = "invalid";
      try {
        bytes = encoded_size(msg);
        const bool sent = publisher.send(msg, sequence + 1, start, bytes);
        id = ++sequence;
        status = sent ? "sent" : "failed";
        if (!sent) {
          RCLCPP_WARN(node->get_logger(), "Grid publication failed");
        }
      } catch (const std::invalid_argument & e) {
        RCLCPP_WARN(node->get_logger(), "Rejected grid: %s", e.what());
      }
      log << id << ',' << start << ',' << source.sec << ',' << source.nanosec << ','
          << bytes << ',' << status << std::endl;
    });
  RCLCPP_INFO(node->get_logger(), "Forwarding coverage to %s", opts.channel.c_str());
  rclcpp::spin(node);
}
}  // namespace robot_cmw_bridge

int main(int argc, char ** argv)
{
  return robot_cmw_bridge::run(argc, argv, "grid_bridge", robot_cmw_bridge::bridge);
}
