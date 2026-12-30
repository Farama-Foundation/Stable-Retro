file(GLOB TESTS *.cpp)
set(TEST_TARGETS)

foreach(test IN LISTS TESTS)
  get_filename_component(TEST_NAME "${test}" NAME_WE)
  if(TEST_NAME STREQUAL "gpu_nes" AND NOT BUILD_GPU_NES)
    continue()
  endif()
  if(TEST_NAME STREQUAL "gpu_atari2600" AND NOT BUILD_GPU_ATARI2600)
    continue()
  endif()
  add_executable(test-${TEST_NAME} ${test})
  if(TEST_NAME STREQUAL "gpu_nes")
    add_dependencies(test-${TEST_NAME} stable_retro_nes_cuda)
  elseif(TEST_NAME STREQUAL "gpu_atari2600")
    add_dependencies(test-${TEST_NAME} stable_retro_atari2600_cuda)
    target_include_directories(
      test-${TEST_NAME}
      PRIVATE "${PROJECT_SOURCE_DIR}/cores/gpu/atari2600"
              "${PROJECT_BINARY_DIR}/src/gpu/stella-generated")
  endif()
  list(APPEND TEST_TARGETS test-${TEST_NAME})
  target_link_libraries(test-${TEST_NAME} retro-base gmock_main)
  add_test(${TEST_NAME} test-${TEST_NAME})
  if(TEST_NAME STREQUAL "gpu_atari2600")
    set_tests_properties(
      ${TEST_NAME}
      PROPERTIES WORKING_DIRECTORY "${PROJECT_SOURCE_DIR}/tests" ENVIRONMENT
                 "RETRO_CORE_PATH=${PYLIB_DIRECTORY}/stable_retro/cores")
  endif()
endforeach()

add_custom_target(build-tests DEPENDS ${TEST_TARGETS})
