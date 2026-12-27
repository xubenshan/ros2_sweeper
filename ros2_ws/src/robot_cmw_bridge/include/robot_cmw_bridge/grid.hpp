// SPDX-License-Identifier: Apache-2.0
#pragma once

#include <cmath>
#include <cstddef>
#include <cstdint>
#include <cstring>
#include <stdexcept>
#include <string_view>

#include <robot_cleaning_interfaces/msg/coverage_status.hpp>

namespace robot_cmw_bridge
{
using Status = robot_cleaning_interfaces::msg::CoverageStatus;

// Strings and cells borrow the original frame. Keep its loan alive while using this view.
struct GridView
{
  uint64_t sequence, stamp_ns;
  std::string_view task_id, map_id, frame_id;
  builtin_interfaces::msg::Time source_stamp, map_load_time;
  geometry_msgs::msg::Pose origin;
  uint32_t width, height;
  float coverage, resolution;
  double path_length_m;
  const int8_t * cells;
  size_t count, cleaned, target;
};

namespace detail
{
// Native byte order for same-host IPC. The fixed header is followed by task_id,
// map_id, frame_id (no terminators), then row-major signed occupancy bytes.
// Copy the header with memcpy so even an unaligned byte buffer is valid.
struct Header
{
  char magic[4];
  uint32_t task_len, map_len, frame_len;
  uint64_t sequence, stamp_ns;
  double path_length_m, x, y, z, qx, qy, qz, qw;
  int32_t sec;
  uint32_t nanosec;
  int32_t load_sec;
  uint32_t load_nanosec;
  uint32_t width, height;
  float coverage, resolution;
};
static_assert(sizeof(Header) == 128, "CMW1 header must be padding-free");

inline size_t frame_size(
  uint32_t width, uint32_t height, size_t task_len, size_t map_len, size_t frame_len)
{
  for (const auto n : {task_len, map_len, frame_len}) {
    if (n == 0 || n > 4096) {
      throw std::invalid_argument("invalid grid identifier length");
    }
  }
  const auto cells = static_cast<uint64_t>(width) * height;
  const size_t prefix = sizeof(Header) + task_len + map_len + frame_len;
  // CMW shared memory accepts messages up to 32 MiB, including the header.
  if (cells == 0 || cells > 32 * 1024 * 1024 - prefix) {
    throw std::invalid_argument("invalid grid dimensions");
  }
  return prefix + static_cast<size_t>(cells);
}

inline void check_header(const Header & h)
{
  if (std::memcmp(h.magic, "CMW1", 4) || !h.sequence || !h.stamp_ns ||
    h.nanosec >= 1000000000 || h.load_nanosec >= 1000000000 ||
    !std::isfinite(h.coverage) || h.coverage < 0 || h.coverage > 1 ||
    !std::isfinite(h.resolution) || h.resolution <= 0 ||
    !std::isfinite(h.path_length_m) || h.path_length_m < 0)
  {
    throw std::invalid_argument("invalid grid header");
  }
  for (double value : {h.x, h.y, h.z, h.qx, h.qy, h.qz, h.qw}) {
    if (!std::isfinite(value)) {
      throw std::invalid_argument("invalid grid origin");
    }
  }
}

inline void check_id(std::string_view id)
{
  if (id.find('\0') != std::string_view::npos) {
    throw std::invalid_argument("embedded NUL in grid identifier");
  }
}

struct Counts
{
  size_t cleaned = 0, target = 0;
};

inline Counts check_cells(const int8_t * cells, size_t count, float coverage)
{
  Counts counts;
  for (size_t i = 0; i < count; ++i) {
    const auto cell = cells[i];
    if (cell == -1) {
      continue;
    }
    if (cell != 0 && cell != 100) {
      throw std::invalid_argument("invalid coverage cell");
    }
    ++counts.target;
    counts.cleaned += cell == 100;
  }
  if (!counts.target ||
    std::abs(static_cast<double>(counts.cleaned) / counts.target - coverage) > 1e-6)
  {
    throw std::invalid_argument("coverage inconsistent with grid");
  }
  return counts;
}
}  // namespace detail

inline size_t encoded_size(const Status & msg)
{
  const auto & grid = msg.covered;
  const auto & info = grid.info;
  const auto size = detail::frame_size(
    info.width, info.height, msg.task_id.size(), msg.map_id.size(), grid.header.frame_id.size());
  if (static_cast<uint64_t>(info.width) * info.height != grid.data.size()) {
    throw std::invalid_argument("grid dimensions and data length disagree");
  }
  return size;
}

inline void encode(
  const Status & msg, uint64_t sequence, uint64_t stamp_ns, uint8_t * out, size_t capacity)
{
  if (!out || capacity < encoded_size(msg)) {
    throw std::invalid_argument("insufficient grid buffer");
  }
  const auto & grid = msg.covered;
  const auto & info = grid.info;
  const auto & p = info.origin.position;
  const auto & q = info.origin.orientation;
  const auto & stamp = grid.header.stamp;
  const detail::Header header{
    {'C', 'M', 'W', '1'}, static_cast<uint32_t>(msg.task_id.size()),
    static_cast<uint32_t>(msg.map_id.size()), static_cast<uint32_t>(grid.header.frame_id.size()),
    sequence, stamp_ns, msg.path_length_m, p.x, p.y, p.z, q.x, q.y, q.z, q.w,
    stamp.sec, stamp.nanosec, info.map_load_time.sec, info.map_load_time.nanosec,
    info.width, info.height, msg.coverage, info.resolution};
  detail::check_header(header);
  detail::check_cells(grid.data.data(), grid.data.size(), msg.coverage);
  std::memcpy(out, &header, sizeof(header));
  out += sizeof(header);
  for (const auto * id : {&msg.task_id, &msg.map_id, &grid.header.frame_id}) {
    detail::check_id(*id);
    std::memcpy(out, id->data(), id->size());
    out += id->size();
  }
  std::memcpy(out, grid.data.data(), grid.data.size());
}

inline GridView decode(const uint8_t * data, size_t size)
{
  if (!data || size < sizeof(detail::Header)) {
    throw std::invalid_argument("truncated grid header");
  }
  detail::Header h;
  std::memcpy(&h, data, sizeof(h));
  detail::check_header(h);
  if (size != detail::frame_size(h.width, h.height, h.task_len, h.map_len, h.frame_len)) {
    throw std::invalid_argument("grid frame length mismatch");
  }
  data += sizeof(h);
  const auto read_id = [&data](uint32_t length) {
      const std::string_view id(reinterpret_cast<const char *>(data), length);
      detail::check_id(id);
      data += length;
      return id;
    };
  GridView view;
  view.sequence = h.sequence;
  view.stamp_ns = h.stamp_ns;
  view.task_id = read_id(h.task_len);
  view.map_id = read_id(h.map_len);
  view.frame_id = read_id(h.frame_len);
  view.source_stamp.sec = h.sec;
  view.source_stamp.nanosec = h.nanosec;
  view.map_load_time.sec = h.load_sec;
  view.map_load_time.nanosec = h.load_nanosec;
  view.origin.position.set__x(h.x).set__y(h.y).set__z(h.z);
  view.origin.orientation.set__x(h.qx).set__y(h.qy).set__z(h.qz).set__w(h.qw);
  view.width = h.width;
  view.height = h.height;
  view.resolution = h.resolution;
  view.path_length_m = h.path_length_m;
  view.coverage = h.coverage;
  view.cells = reinterpret_cast<const int8_t *>(data);
  view.count = static_cast<size_t>(h.width) * h.height;
  const auto counts = detail::check_cells(view.cells, view.count, view.coverage);
  view.cleaned = counts.cleaned;
  view.target = counts.target;
  return view;
}
}  // namespace robot_cmw_bridge
