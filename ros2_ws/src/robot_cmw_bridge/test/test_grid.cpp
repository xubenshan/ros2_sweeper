// SPDX-License-Identifier: Apache-2.0
#include "robot_cmw_bridge/grid.hpp"

#include <algorithm>
#include <limits>
#include <vector>

#include <gtest/gtest.h>

namespace robot_cmw_bridge
{
namespace
{
Status sample()
{
  Status msg;
  msg.task_id = "multi_room";
  msg.map_id = "19873";
  msg.coverage = 2.0F / 3;
  msg.path_length_m = 5.75;
  auto & grid = msg.covered;
  grid.header.frame_id = "map";
  grid.header.stamp.set__sec(23).set__nanosec(17);
  grid.info.map_load_time.set__sec(4).set__nanosec(5);
  grid.info.resolution = 0.05F;
  grid.info.width = 3;
  grid.info.height = 2;
  grid.info.origin.position.set__x(-1.5).set__y(2.0).set__z(0.125);
  grid.info.origin.orientation.set__z(0.6).set__w(0.8);
  grid.data = {100, -1, 0, -1, 100, -1};
  return msg;
}

TEST(GridCodec, UnalignedRoundTripBorrowsCellsAndIdentifiers)
{
  const auto msg = sample();
  const auto size = encoded_size(msg);
  std::vector<uint8_t> buffer(size + 2, 0x31);
  auto * frame = buffer.data() + 1;
  encode(msg, 7, 12345678901ULL, frame, size);
  const auto view = decode(frame, size);
  EXPECT_EQ(view.sequence, 7U);
  EXPECT_EQ(view.stamp_ns, 12345678901ULL);
  EXPECT_EQ(view.task_id, msg.task_id);
  EXPECT_EQ(view.map_id, msg.map_id);
  EXPECT_EQ(view.frame_id, msg.covered.header.frame_id);
  EXPECT_EQ(view.source_stamp, msg.covered.header.stamp);
  EXPECT_EQ(view.map_load_time, msg.covered.info.map_load_time);
  EXPECT_EQ(view.origin, msg.covered.info.origin);
  EXPECT_EQ(view.resolution, msg.covered.info.resolution);
  EXPECT_EQ(view.path_length_m, msg.path_length_m);
  EXPECT_EQ(view.coverage, msg.coverage);
  EXPECT_EQ(view.width, 3U);
  EXPECT_EQ(view.height, 2U);
  EXPECT_EQ(view.cleaned, 2U);
  EXPECT_EQ(view.target, 3U);
  ASSERT_EQ(view.count, msg.covered.data.size());
  EXPECT_TRUE(std::equal(msg.covered.data.begin(), msg.covered.data.end(), view.cells));
  EXPECT_EQ(reinterpret_cast<const uint8_t *>(view.cells), frame + size - view.count);
  EXPECT_EQ(reinterpret_cast<const uint8_t *>(view.task_id.data()), frame + 128);
  EXPECT_EQ(buffer.front(), 0x31);
  EXPECT_EQ(buffer.back(), 0x31);
}

TEST(GridCodec, RejectsNullTruncatedAndOversizedBuffers)
{
  const auto msg = sample();
  const size_t size = encoded_size(msg);
  std::vector<uint8_t> bytes(size + 1);
  EXPECT_THROW(encode(msg, 1, 2, nullptr, size), std::invalid_argument);
  EXPECT_THROW(encode(msg, 1, 2, bytes.data(), size - 1), std::invalid_argument);
  encode(msg, 1, 2, bytes.data(), size);
  EXPECT_THROW(decode(nullptr, size), std::invalid_argument);
  for (size_t length = 0; length < size; ++length) {
    EXPECT_THROW(decode(bytes.data(), length), std::invalid_argument);
  }
  EXPECT_THROW(decode(bytes.data(), size + 1), std::invalid_argument);
}

TEST(GridCodec, RejectsImpossibleLayoutsBeforeLoan)
{
  auto msg = sample();
  msg.covered.data.pop_back();
  EXPECT_THROW(encoded_size(msg), std::invalid_argument);
  msg.covered.info.width = 0;
  EXPECT_THROW(encoded_size(msg), std::invalid_argument);
  msg.covered.info.width = msg.covered.info.height = std::numeric_limits<uint32_t>::max();
  EXPECT_THROW(encoded_size(msg), std::invalid_argument);
  msg = sample();
  msg.task_id.clear();
  EXPECT_THROW(encoded_size(msg), std::invalid_argument);
  msg.task_id.assign(4097, 'a');
  EXPECT_THROW(encoded_size(msg), std::invalid_argument);
}

TEST(GridCodec, RejectsInvalidSourceData)
{
  std::vector<uint8_t> bytes(encoded_size(sample()));
  const auto write = [&bytes](const Status & msg) {
      encode(msg, 1, 2, bytes.data(), bytes.size());
    };
  auto msg = sample();
  msg.coverage = std::numeric_limits<float>::quiet_NaN();
  EXPECT_THROW(write(msg), std::invalid_argument);
  msg.coverage = 0;
  EXPECT_THROW(write(msg), std::invalid_argument);
  msg.covered.data.assign(6, -1);
  EXPECT_THROW(write(msg), std::invalid_argument);
  msg.covered.data.assign(6, 0);
  EXPECT_NO_THROW(write(msg));
  msg.covered.data[0] = 1;
  EXPECT_THROW(write(msg), std::invalid_argument);
  msg = sample();
  msg.covered.header.stamp.nanosec = 1000000000;
  EXPECT_THROW(write(msg), std::invalid_argument);
  msg = sample();
  msg.covered.info.resolution = 0;
  EXPECT_THROW(write(msg), std::invalid_argument);
  msg = sample();
  msg.path_length_m = -1;
  EXPECT_THROW(write(msg), std::invalid_argument);
  msg = sample();
  msg.map_id[1] = '\0';
  EXPECT_THROW(write(msg), std::invalid_argument);
}

TEST(GridCodec, ValidatesWireHeaderAndRecomputesCoverageAtReceiver)
{
  const auto msg = sample();
  std::vector<uint8_t> bytes(encoded_size(msg));
  encode(msg, 1, 2, bytes.data(), bytes.size());
  auto corrupt = [&bytes](size_t index, uint8_t value) {
      auto damaged = bytes;
      damaged[index] = value;
      EXPECT_THROW(decode(damaged.data(), damaged.size()), std::invalid_argument);
    };
  corrupt(3, '2');  // Unsupported version.
  corrupt(4, 0xff);  // Wrong task length.
  corrupt(128, 0);  // NUL inside the task ID.
  corrupt(bytes.size() - 1, 42);  // Unknown occupancy value.
  corrupt(bytes.size() - 2, 0);  // Allowed value, incorrect coverage.
}
}  // namespace
}  // namespace robot_cmw_bridge
