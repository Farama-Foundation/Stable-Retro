if(CMAKE_SYSTEM_NAME STREQUAL "Linux")
  # An editable install or a reused wheel staging directory can still contain
  # importable extensions from the previous configuration.
  set(_disabled_modules)
  if(NOT BUILD_GPU_ATARI2600)
    list(APPEND _disabled_modules _atari2600_cuda)
  endif()
  if(NOT BUILD_GPU_GB)
    list(APPEND _disabled_modules _gb_cuda)
  endif()
  if(NOT BUILD_GPU_NES)
    list(APPEND _disabled_modules _nes_cuda)
  endif()
  if(NOT BUILD_GPU_GENESIS AND NOT BUILD_GPU_GENESIS_PROBE)
    list(APPEND _disabled_modules _genesis_cuda)
  endif()
  if(NOT BUILD_GPU_NES
     AND NOT BUILD_GPU_GENESIS
     AND NOT BUILD_GPU_ATARI2600
     AND NOT BUILD_GPU_GB)
    list(APPEND _disabled_modules _gpu_cuda)
  endif()
  foreach(module IN LISTS _disabled_modules)
    set(_output "${PYLIB_DIRECTORY}/stable_retro/${module}")
    file(REMOVE "${_output}${PYEXT_SUFFIX}" "${_output}.so")
    if(Python_SOABI)
      file(REMOVE "${_output}.${Python_SOABI}.so")
    endif()
  endforeach()
endif()

if(NOT
   (BUILD_GPU_ATARI2600
    OR BUILD_GPU_GB
    OR BUILD_GPU_NES
    OR BUILD_GPU_GENESIS
    OR BUILD_GPU_GENESIS_PROBE))
  return()
endif()
if(NOT BUILD_PYTHON)
  message(FATAL_ERROR "GPU targets require BUILD_PYTHON")
endif()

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
set(GPU_CORES_DIR "${PROJECT_SOURCE_DIR}/cores/gpu")
set(GPU_CODEGEN_INPUTS "${GPU_CORES_DIR}/common/codegen.py")

if(BUILD_GPU_GB)
  set(GB_PORT "${GPU_CORES_DIR}/gb")
  set(GB_GEN "${CMAKE_CURRENT_BINARY_DIR}/gambatte-generated")
  set(WASI_SDK_PREFIX
      "$ENV{WASI_SDK_PREFIX}"
      CACHE PATH "Path to WASI SDK 25.0")
  find_program(GB_WASM2C wasm2c REQUIRED)
  if(NOT EXISTS "${WASI_SDK_PREFIX}/bin/clang++")
    message(
      FATAL_ERROR "BUILD_GPU_GB requires WASI SDK 25.0. Set WASI_SDK_PREFIX.")
  endif()
  file(
    GLOB_RECURSE
    GB_INPUTS
    CONFIGURE_DEPENDS
    "${PROJECT_SOURCE_DIR}/cores/gb/common/*.h"
    "${PROJECT_SOURCE_DIR}/cores/gb/libgambatte/*.h"
    "${PROJECT_SOURCE_DIR}/cores/gb/libgambatte/src/*.cpp")
  add_custom_command(
    OUTPUT "${GB_GEN}/frame.inc" "${GB_GEN}/host.inc"
           "${GB_GEN}/host_initial.inc" "${GB_GEN}/module.inc"
    COMMAND "${Python_EXECUTABLE}" "${GB_PORT}/build.py" "${GB_GEN}"
            "${WASI_SDK_PREFIX}" "${GB_WASM2C}"
    DEPENDS "${GB_PORT}/build.py"
            "${GB_PORT}/frontend.cpp"
            "${GB_PORT}/profile.h"
            "${GB_PORT}/generate_device.py"
            "${PROJECT_SOURCE_DIR}/cores/gb/Makefile.common"
            "${PROJECT_SOURCE_DIR}/cores/gb/COPYING"
            ${GB_INPUTS}
    VERBATIM)
  add_library(
    stable_retro_gb_cuda MODULE
    "${GB_PORT}/batch.cu"
    "${GB_PORT}/frame.cu"
    "${GB_PORT}/host.cpp"
    "${GB_GEN}/frame.inc"
    "${GB_GEN}/host.inc"
    "${GB_GEN}/host_initial.inc"
    "${GB_GEN}/module.inc")
  target_include_directories(
    stable_retro_gb_cuda
    PRIVATE "${PROJECT_SOURCE_DIR}/src"
            "${PROJECT_SOURCE_DIR}/third-party/pybind11/include"
            ${Python_INCLUDE_DIRS})
  target_include_directories(stable_retro_gb_cuda SYSTEM PRIVATE "${GB_GEN}")
  target_compile_options(
    stable_retro_gb_cuda
    PRIVATE
      $<$<COMPILE_LANGUAGE:CUDA>:-Xptxas=-O3;-Xcompiler=-fvisibility=hidden>)
  target_link_libraries(stable_retro_gb_cuda PRIVATE Python::Module)
  set_target_properties(
    stable_retro_gb_cuda
    PROPERTIES CUDA_STANDARD 14
               CUDA_STANDARD_REQUIRED ON
               CUDA_RUNTIME_LIBRARY Static
               CUDA_ARCHITECTURES "${STABLE_RETRO_CUDA_ARCHITECTURES}"
               PREFIX ""
               OUTPUT_NAME "_gb_cuda"
               SUFFIX "${PYEXT_SUFFIX}"
               LIBRARY_OUTPUT_DIRECTORY "${PYLIB_DIRECTORY}/stable_retro")
  add_dependencies(stable_retro stable_retro_gb_cuda)
endif()

if(BUILD_GPU_ATARI2600)
  set(ATARI_PORT "${GPU_CORES_DIR}/atari2600")
  set(ATARI_GEN "${CMAKE_CURRENT_BINARY_DIR}/stella-generated")
  set(ATARI_HEADERS)
  foreach(
    name
    execution
    legacy_fields
    opcodes
    state_fields
    tables
    tia_enums
    profile
    validate_bools)
    list(APPEND ATARI_HEADERS "${ATARI_GEN}/${name}.inc")
  endforeach()
  file(READ "${ATARI_PORT}/source_hashes.json" ATARI_HASHES)
  string(JSON ATARI_INPUT_COUNT LENGTH "${ATARI_HASHES}")
  math(EXPR LAST_INPUT "${ATARI_INPUT_COUNT} - 1")
  set(ATARI_INPUTS)
  foreach(input_index RANGE 0 ${LAST_INPUT} 1)
    string(JSON name MEMBER "${ATARI_HASHES}" ${input_index})
    list(APPEND ATARI_INPUTS
         "${PROJECT_SOURCE_DIR}/cores/atari2600/stella/src/emucore/${name}")
  endforeach()
  set_property(
    DIRECTORY
    APPEND
    PROPERTY CMAKE_CONFIGURE_DEPENDS "${ATARI_PORT}/source_hashes.json")
  add_custom_command(
    OUTPUT ${ATARI_HEADERS}
    COMMAND "${Python_EXECUTABLE}" "${ATARI_PORT}/generate_machine.py"
            "${ATARI_GEN}"
    DEPENDS "${ATARI_PORT}/generate_machine.py"
            "${ATARI_PORT}/source_hashes.json"
            "${ATARI_PORT}/machine.h"
            "${ATARI_PORT}/legacy_state.h"
            "${PROJECT_SOURCE_DIR}/stable_retro/gpu/atari2600_profiles.json"
            "${PROJECT_SOURCE_DIR}/cores/atari2600/stella/license.txt"
            ${ATARI_INPUTS}
    VERBATIM)
  add_library(stable_retro_atari2600_cuda MODULE "${ATARI_PORT}/machine.cu"
                                                 ${ATARI_HEADERS})
  target_include_directories(
    stable_retro_atari2600_cuda
    PRIVATE "${ATARI_GEN}" "${PROJECT_SOURCE_DIR}/src"
            "${PROJECT_SOURCE_DIR}/third-party/pybind11/include"
            ${Python_INCLUDE_DIRS})
  target_compile_options(
    stable_retro_atari2600_cuda
    PRIVATE
      $<$<COMPILE_LANGUAGE:CUDA>:-Xptxas=-O1;--fmad=false;-Xcompiler=-fwrapv>)
  target_link_libraries(stable_retro_atari2600_cuda PRIVATE Python::Module)
  set_target_properties(
    stable_retro_atari2600_cuda
    PROPERTIES CUDA_STANDARD 14
               CUDA_STANDARD_REQUIRED ON
               CUDA_RUNTIME_LIBRARY Static
               CUDA_ARCHITECTURES "${STABLE_RETRO_CUDA_ARCHITECTURES}"
               PREFIX ""
               OUTPUT_NAME "_atari2600_cuda"
               SUFFIX "${PYEXT_SUFFIX}"
               LIBRARY_OUTPUT_DIRECTORY "${PYLIB_DIRECTORY}/stable_retro")
  add_dependencies(stable_retro stable_retro_atari2600_cuda)
endif()

if(BUILD_GPU_NES)
  if(NOT CMAKE_SYSTEM_PROCESSOR MATCHES "^(x86_64|AMD64)$")
    message(
      FATAL_ERROR "The FCEUmm CUDA prototype requires a Linux x86-64 host")
  endif()
  file(
    GLOB_RECURSE
    NES_CUDA_INPUTS
    CONFIGURE_DEPENDS
    "${GPU_CORES_DIR}/nes/*.py"
    "${GPU_CORES_DIR}/nes/*.inc"
    "${GPU_CORES_DIR}/nes/*.json"
    "${PROJECT_SOURCE_DIR}/cores/nes/src/*.c"
    "${PROJECT_SOURCE_DIR}/cores/nes/src/*.h")
  list(FILTER NES_CUDA_INPUTS EXCLUDE REGEX "/cores/gpu/nes/build/")
  add_custom_command(
    OUTPUT "${GPU_CORES_DIR}/nes/build/machine_generated.h"
           "${GPU_CORES_DIR}/nes/build/machine_license.h"
    COMMAND "${Python_EXECUTABLE}" "${GPU_CORES_DIR}/nes/generate_machine.py"
    DEPENDS ${NES_CUDA_INPUTS} ${GPU_CODEGEN_INPUTS}
            "${PROJECT_SOURCE_DIR}/cores/nes/Copying"
    WORKING_DIRECTORY "${PROJECT_SOURCE_DIR}"
    VERBATIM)
  add_library(
    stable_retro_nes_cuda MODULE
    "${GPU_CORES_DIR}/nes/machine.cu"
    "${GPU_CORES_DIR}/nes/build/machine_generated.h"
    "${GPU_CORES_DIR}/nes/build/machine_license.h")
  target_include_directories(
    stable_retro_nes_cuda
    PRIVATE "${PROJECT_SOURCE_DIR}/src"
            "${PROJECT_SOURCE_DIR}/third-party/pybind11/include"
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

if(BUILD_GPU_ATARI2600
   OR BUILD_GPU_GB
   OR BUILD_GPU_NES
   OR BUILD_GPU_GENESIS)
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
    "${GPU_CORES_DIR}/genesis/*.py"
    "${GPU_CORES_DIR}/genesis/*.c"
    "${GPU_CORES_DIR}/genesis/*.cu"
    "${GPU_CORES_DIR}/genesis/*.h"
    "${GPU_CORES_DIR}/genesis/*.inc"
    "${GPU_CORES_DIR}/genesis/*.json"
    "${PROJECT_SOURCE_DIR}/cores/genesis/*.c"
    "${PROJECT_SOURCE_DIR}/cores/genesis/*.h"
    "${PROJECT_SOURCE_DIR}/third-party/pybind11/include/*.h")
  list(FILTER GENESIS_CUDA_INPUTS EXCLUDE REGEX "/cores/gpu/genesis/build/")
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
      "${Python_EXECUTABLE}" "${GPU_CORES_DIR}/genesis/build.py" --nvcc
      "${CMAKE_CUDA_COMPILER}" --arch "${STABLE_RETRO_GENESIS_CUDA_ARCH}"
      --output-dir "${PYLIB_DIRECTORY}/stable_retro"
    DEPENDS ${GENESIS_CUDA_INPUTS}
            ${GPU_CODEGEN_INPUTS}
            "${CMAKE_CURRENT_SOURCE_DIR}/execution_cuda.h"
            "${CMAKE_CURRENT_SOURCE_DIR}/batch_cuda.h"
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
