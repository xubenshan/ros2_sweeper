cmake_minimum_required(VERSION 3.16)
project(robot_cmw_bridge LANGUAGES CXX ASM)
find_package(ament_cmake REQUIRED)
find_package(robot_cleaning_interfaces REQUIRED)

# The regular sweeper workspace must also build without the external checkout.
set(CMW_SOURCE_DIR "" CACHE PATH "Path to the frozen CMW checkout")
if(CMW_SOURCE_DIR)
  find_package(rclcpp REQUIRED)
  find_package(std_msgs REQUIRED)
  find_package(Git REQUIRED)
  # Compare the working files to the pinned commit, including staged changes.
  # Documentation edits in a shared checkout do not change the library.
  set(frozen_cmw "e53f57e383c05a08c640eeb0574c85de58209a96")
  execute_process(COMMAND "${GIT_EXECUTABLE}" -C "${CMW_SOURCE_DIR}"
    diff --quiet "${frozen_cmw}" -- . ":(exclude)*.md" RESULT_VARIABLE dirty)
  if(NOT dirty EQUAL 0)
    message(FATAL_ERROR "CMW_SOURCE_DIR must match freeze-e53f57e (Markdown edits allowed)")
  endif()

  function(add_frozen_cmw)
    set(BUILD_TESTING OFF)
    set(CMW_BUILD_BENCHMARKS OFF)
    add_subdirectory("${CMW_SOURCE_DIR}" "${CMAKE_CURRENT_BINARY_DIR}/cmw" EXCLUDE_FROM_ALL)
  endfunction()
  add_frozen_cmw()
  foreach(program grid_bridge grid_receiver)
    add_executable(${program} src/${program}.cpp)
    target_compile_features(${program} PRIVATE cxx_std_17)
    target_include_directories(${program} PRIVATE include)
    target_link_libraries(${program} cmw)
    ament_target_dependencies(${program} rclcpp std_msgs robot_cleaning_interfaces)
    install(TARGETS ${program} DESTINATION lib/${PROJECT_NAME})
  endforeach()
  install(PROGRAMS test/verify_bridge.py DESTINATION lib/${PROJECT_NAME})
else()
  message(STATUS "CMW integration disabled. Set -DCMW_SOURCE_DIR=/path/to/cmw to enable.")
endif()

if(BUILD_TESTING)
  find_package(ament_cmake_gtest REQUIRED)
  ament_add_gtest(test_grid test/test_grid.cpp)
  target_compile_features(test_grid PRIVATE cxx_std_17)
  target_include_directories(test_grid PRIVATE include)
  ament_target_dependencies(test_grid robot_cleaning_interfaces)
  if(CMW_SOURCE_DIR)
    find_package(ament_cmake_test REQUIRED)
    ament_add_test(coverage_bridge GENERATE_RESULT_FOR_RETURN_CODE_ZERO
      COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/test/verify_bridge.py"
        --bin-dir "$<TARGET_FILE_DIR:grid_bridge>"
      ENV "CMW_PATH=${CMW_SOURCE_DIR}" "ROS_AUTOMATIC_DISCOVERY_RANGE=LOCALHOST" TIMEOUT 100)
  endif()
endif()
ament_package()
