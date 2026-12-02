if(CMAKE_VERSION VERSION_LESS 3.24)
  message(FATAL_ERROR "The optional CUDA backend requires CMake 3.24 or newer")
endif()
if(NOT CMAKE_SYSTEM_NAME STREQUAL "Linux")
  message(
    FATAL_ERROR "The experimental GPU targets currently support Linux only")
endif()

include(CheckLanguage)
check_language(CUDA)
if(NOT CMAKE_CUDA_COMPILER)
  message(FATAL_ERROR "CUDA compiler not found; set CUDACXX to nvcc")
endif()
enable_language(CUDA)

if(CMAKE_CUDA_COMPILER_VERSION VERSION_LESS 12.0)
  message(FATAL_ERROR "The optional GPU backends require CUDA 12 or newer")
endif()

set(STABLE_RETRO_CUDA_ARCHITECTURES
    native
    CACHE STRING "CUDA architectures for the GPU backend")

if(BUILD_GPU_NES)
  if(NOT CMAKE_SYSTEM_PROCESSOR MATCHES "^(x86_64|AMD64)$")
    message(
      FATAL_ERROR "The FCEUmm CUDA prototype requires a Linux x86-64 host")
  endif()
  file(
    GLOB_RECURSE
    NES_CUDA_INPUTS
    CONFIGURE_DEPENDS
    "${CMAKE_CURRENT_SOURCE_DIR}/nes/*.py"
    "${CMAKE_CURRENT_SOURCE_DIR}/nes/*.inc"
    "${CMAKE_CURRENT_SOURCE_DIR}/nes/*.json"
    "${PROJECT_SOURCE_DIR}/cores/nes/src/*.c"
    "${PROJECT_SOURCE_DIR}/cores/nes/src/*.h")
  list(FILTER NES_CUDA_INPUTS EXCLUDE REGEX "/src/gpu/nes/build/")
  add_custom_command(
    OUTPUT "${CMAKE_CURRENT_SOURCE_DIR}/nes/build/machine_generated.h"
           "${CMAKE_CURRENT_SOURCE_DIR}/nes/build/machine_license.h"
    COMMAND "${Python_EXECUTABLE}"
            "${CMAKE_CURRENT_SOURCE_DIR}/nes/generate_machine.py"
    DEPENDS ${NES_CUDA_INPUTS}
            "${CMAKE_CURRENT_SOURCE_DIR}/genesis/generate_machine.py"
            "${CMAKE_CURRENT_SOURCE_DIR}/genesis/generate.py"
            "${PROJECT_SOURCE_DIR}/cores/nes/Copying"
    WORKING_DIRECTORY "${PROJECT_SOURCE_DIR}"
    VERBATIM)
  add_library(
    stable_retro_nes_cuda MODULE nes/machine.cu nes/build/machine_generated.h
                                 nes/build/machine_license.h)
  target_include_directories(
    stable_retro_nes_cuda
    PRIVATE "${PROJECT_SOURCE_DIR}/third-party/pybind11/include"
            ${Python_INCLUDE_DIRS})
  target_compile_options(
    stable_retro_nes_cuda
    PRIVATE $<$<COMPILE_LANGUAGE:CUDA>:-Xptxas=-O1;-diag-error=20011,20014>)
  target_link_libraries(stable_retro_nes_cuda PRIVATE Python::Module)
  set_target_properties(
    stable_retro_nes_cuda
    PROPERTIES CXX_STANDARD 14
               CUDA_STANDARD 14
               CUDA_STANDARD_REQUIRED ON
               CUDA_RUNTIME_LIBRARY Static
               PREFIX ""
               OUTPUT_NAME "_nes_cuda"
               SUFFIX "${PYEXT_SUFFIX}"
               LIBRARY_OUTPUT_DIRECTORY "${PYLIB_DIRECTORY}/stable_retro")
  set_target_properties(
    stable_retro_nes_cuda PROPERTIES CUDA_ARCHITECTURES
                                     "${STABLE_RETRO_CUDA_ARCHITECTURES}")
  add_dependencies(stable_retro stable_retro_nes_cuda)
endif()

if(BUILD_GPU_NES OR BUILD_GPU_GENESIS)
  add_library(stable_retro_gpu_cuda MODULE scenario_cuda.cu)
  target_include_directories(
    stable_retro_gpu_cuda
    PRIVATE "${PROJECT_SOURCE_DIR}/third-party/pybind11/include"
            ${Python_INCLUDE_DIRS})
  target_link_libraries(stable_retro_gpu_cuda PRIVATE Python::Module)
  set_target_properties(
    stable_retro_gpu_cuda
    PROPERTIES CUDA_STANDARD 14
               CUDA_STANDARD_REQUIRED ON
               CUDA_RUNTIME_LIBRARY Static
               CUDA_ARCHITECTURES "${STABLE_RETRO_CUDA_ARCHITECTURES}"
               PREFIX ""
               OUTPUT_NAME "_gpu_cuda"
               SUFFIX "${PYEXT_SUFFIX}"
               LIBRARY_OUTPUT_DIRECTORY "${PYLIB_DIRECTORY}/stable_retro")
  add_dependencies(stable_retro stable_retro_gpu_cuda)
endif()

if(BUILD_GPU_GENESIS OR BUILD_GPU_GENESIS_PROBE)
  if(NOT CMAKE_SYSTEM_PROCESSOR MATCHES "^(x86_64|AMD64)$")
    message(
      FATAL_ERROR "The Genesis CUDA prototype requires a Linux x86-64 host")
  endif()
  set(STABLE_RETRO_GENESIS_CUDA_ARCH
      89
      CACHE STRING "CUDA architecture for the Genesis backend")
  execute_process(
    COMMAND "${Python_EXECUTABLE}" -c
            "import sysconfig; print(sysconfig.get_config_var('EXT_SUFFIX'))"
    OUTPUT_VARIABLE GENESIS_PYEXT_SUFFIX
    OUTPUT_STRIP_TRAILING_WHITESPACE COMMAND_ERROR_IS_FATAL ANY)
  set(GENESIS_CUDA_MODULE
      "${PYLIB_DIRECTORY}/stable_retro/_genesis_cuda${GENESIS_PYEXT_SUFFIX}")
  file(
    GLOB_RECURSE
    GENESIS_CUDA_INPUTS
    CONFIGURE_DEPENDS
    "${CMAKE_CURRENT_SOURCE_DIR}/genesis/*.py"
    "${CMAKE_CURRENT_SOURCE_DIR}/genesis/*.c"
    "${CMAKE_CURRENT_SOURCE_DIR}/genesis/*.cu"
    "${CMAKE_CURRENT_SOURCE_DIR}/genesis/*.h"
    "${CMAKE_CURRENT_SOURCE_DIR}/genesis/*.inc"
    "${CMAKE_CURRENT_SOURCE_DIR}/genesis/*.json"
    "${PROJECT_SOURCE_DIR}/cores/genesis/*.c"
    "${PROJECT_SOURCE_DIR}/cores/genesis/*.h"
    "${PROJECT_SOURCE_DIR}/third-party/pybind11/include/*.h")
  list(FILTER GENESIS_CUDA_INPUTS EXCLUDE REGEX "/src/gpu/genesis/build/")
  set(GENESIS_CUDA_CONFIG
      "${CMAKE_CURRENT_BINARY_DIR}/CMakeFiles/genesis_cuda_build_config.txt")
  file(
    GENERATE
    OUTPUT "${GENESIS_CUDA_CONFIG}"
    CONTENT
      "compiler=${CMAKE_CUDA_COMPILER}\narch=${STABLE_RETRO_GENESIS_CUDA_ARCH}\npython=${Python_EXECUTABLE}\noutput=${GENESIS_CUDA_MODULE}\n"
  )
  add_custom_command(
    OUTPUT "${GENESIS_CUDA_MODULE}"
    COMMAND
      "${Python_EXECUTABLE}" "${PROJECT_SOURCE_DIR}/src/gpu/genesis/build.py"
      --nvcc "${CMAKE_CUDA_COMPILER}" --arch "${STABLE_RETRO_GENESIS_CUDA_ARCH}"
      --output-dir "${PYLIB_DIRECTORY}/stable_retro"
    DEPENDS ${GENESIS_CUDA_INPUTS}
            "${CMAKE_CURRENT_SOURCE_DIR}/execution_cuda.h"
            "${GENESIS_CUDA_CONFIG}"
            "${CMAKE_CURRENT_LIST_FILE}"
            "${PROJECT_SOURCE_DIR}/stable_retro/gpu/genesis_profiles.json"
            "${PROJECT_SOURCE_DIR}/cores/genesis/LICENSE.txt"
    WORKING_DIRECTORY "${PROJECT_SOURCE_DIR}"
    VERBATIM)
  add_custom_target(stable_retro_genesis_cuda DEPENDS "${GENESIS_CUDA_MODULE}")
  if(BUILD_GPU_GENESIS)
    add_dependencies(stable_retro stable_retro_genesis_cuda)
  endif()
  if(BUILD_GPU_GENESIS_PROBE)
    add_custom_target(stable_retro_genesis_cuda_probe
                      DEPENDS stable_retro_genesis_cuda)
  endif()
endif()
