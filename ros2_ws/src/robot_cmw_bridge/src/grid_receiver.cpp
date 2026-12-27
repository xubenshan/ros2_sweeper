// SPDX-License-Identifier: Apache-2.0
#include <thread>
#include "robot_cmw_bridge/runtime.hpp"

namespace robot_cmw_bridge
{
// Each reader is called serially. The two readers never hold a common file lock.
// Views and borrowed buffers are consumed entirely inside the callback.
class Reader
{
public:
  Reader(const fs::path & dir, bool record, int delay_ms)
  : role_(record ? "recorder" : "monitor"), delay_(delay_ms),
    log_(output(dir / (role_ + ".csv")))
  {
    if (record) {
      capture_ = output(dir / "grids.bin");
    }
    log_ << "sequence,stamp_ns,source_sec,source_nanosec,latency_ns,cleaned,target,"
         << "coverage,path_length_m,bytes" << std::endl;
  }

  void handle(const uint8_t * data, size_t size)
  {
    const auto entry = now_ns();
    try {
      const auto grid = decode(data, size);
      if (grid.stamp_ns > entry) {
        throw std::invalid_argument("non-local monotonic timestamp");
      }
      if (capture_.is_open()) {
        if (delay_ && grid.sequence % 10 == 1) {
          ++pauses_;
          std::this_thread::sleep_for(std::chrono::milliseconds(delay_));
        }
        const auto length = static_cast<uint32_t>(size);
        capture_.write(reinterpret_cast<const char *>(&length), sizeof(length));
        capture_.write(reinterpret_cast<const char *>(data), size).flush();
      } else {
        std::cout << "task=" << grid.task_id << " frame=" << grid.sequence
                  << " coverage=" << 100.0 * grid.cleaned / grid.target
                  << "% path=" << grid.path_length_m << "m" << std::endl;
      }
      log_ << grid.sequence << ',' << grid.stamp_ns << ',' << grid.source_stamp.sec << ','
           << grid.source_stamp.nanosec << ',' << entry - grid.stamp_ns << ',' << grid.cleaned
           << ',' << grid.target << ',' << grid.coverage << ',' << grid.path_length_m
           << ',' << size << std::endl;
    } catch (const std::invalid_argument & e) {
      ++invalid_;
      std::cerr << role_ << " rejected grid: " << e.what() << std::endl;
    } catch (const std::ios_base::failure & e) {
      // Do not throw across a CMW coroutine boundary on disk failure.
      std::cerr << role_ << " write failed: " << e.what() << std::endl;
      failed_ = true;
      rclcpp::shutdown();
    }
  }

  void summary(std::ostream & out, const cmw::SubscriberBase * subscriber) const
  {
    if (failed_) {
      throw std::runtime_error(role_ + " output incomplete");
    }
    out << role_ << ',';
    if (subscriber) {
      const auto s = subscriber->GetPendingQueueStats();
      out << s.received << ',' << s.dequeued << ',' << s.Dropped() << ',' << s.blocked
          << ',' << s.dropped_timeout << ',' << s.dropped_overload;
    } else {
      out << ",,,,,";  // ROS 2 does not expose CMW queue counters.
    }
    out << ',' << invalid_ << ',' << pauses_ << std::endl;
  }

private:
  std::string role_;
  int delay_;
  std::ofstream log_, capture_;
  uint64_t invalid_ = 0, pauses_ = 0;
  bool failed_ = false;
};

std::shared_ptr<cmw::SubscriberBase> subscribe(
  cmw::Node & node, const cmw::SubscriberConfig & config, Reader & reader)
{
  if (config.transport_mode == cmw::config::SHM_ZERO_COPY) {
    return node.CreateZeroCopySubscriber(config, [&reader](const auto & block) {
      reader.handle(block->data(), block->size());
    });
  }
  return node.CreateSubscriber<std::string>(config, [&reader](const auto & bytes) {
    reader.handle(reinterpret_cast<const uint8_t *>(bytes->data()), bytes->size());
  });
}

void receive(const rclcpp::Node::SharedPtr & node, const Options & opts)
{
  const auto delay = node->declare_parameter<int>("delay_ms", 0);
  const auto capacity = node->declare_parameter<int>("wait_capacity", 8);
  if (delay < 0 || delay > 5000 || capacity < 0 || capacity > 65536) {
    throw std::invalid_argument("delay_ms or wait_capacity outside supported range");
  }
  auto stats = output(opts.dir / "queues.csv");
  stats << "reader,received,dequeued,dropped,blocked,timeout,overload,invalid,pauses" << std::endl;
  Reader monitor(opts.dir, false, 0);
  Reader recorder(opts.dir, true, delay);
  std::shared_ptr<cmw::SubscriberBase> slow, fast;

  if (opts.mode == cmw::config::MODE_DEFAULT) {
    // Two independent callback groups model two serial readers on two workers.
    rclcpp::SubscriptionOptions options;
    options.callback_group = node->create_callback_group(rclcpp::CallbackGroupType::MutuallyExclusive);
    auto record = node->create_subscription<Bytes>(
      opts.channel, 10, [&](const Bytes & b) {
        recorder.handle(b.data.data(), b.data.size());
      }, options);
    auto display = node->create_subscription<Bytes>(
      opts.channel, 1, [&](const Bytes & b) {
        monitor.handle(b.data.data(), b.data.size());
      });
    rclcpp::executors::MultiThreadedExecutor executor(rclcpp::ExecutorOptions(), 2);
    executor.add_node(node);
    executor.spin();
  } else {
    auto logger = endpoint("recorder");
    auto display = endpoint("monitor");
    cmw::SubscriberConfig config;
    config.channel_name = opts.channel;
    config.transport_mode = opts.mode;
    config.pending_queue_size = 1;
    config.overflow_policy = cmw::OverflowPolicy::BLOCK;
    config.block_timeout_ms = 100;
    config.fanout_wait_capacity = capacity;
    // Keep the slow reader first in both arms of the isolation experiment.
    slow = subscribe(*logger, config, recorder);
    config.overflow_policy = cmw::OverflowPolicy::KEEP_LATEST;
    config.fanout_wait_capacity = cmw::DEFAULT_FANOUT_WAIT_CAPACITY;
    fast = subscribe(*display, config, monitor);
    if (!slow || !fast) {
      throw std::runtime_error("CMW subscription failed");
    }
    // The launcher starts its transient-local ROS reader only after both SHM
    // subscriptions exist. SHM does not replay a grid sent with no readers.
    output(opts.dir / "receiver.ready").close();
    rclcpp::spin(node);
    slow->Shutdown();
    fast->Shutdown();
  }
  monitor.summary(stats, fast.get());
  recorder.summary(stats, slow.get());
}
}  // namespace robot_cmw_bridge

int main(int argc, char ** argv)
{
  return robot_cmw_bridge::run(argc, argv, "grid_receiver", robot_cmw_bridge::receive);
}
