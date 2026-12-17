cmake_minimum_required(VERSION 3.24)

project(
    symon-cuda
    VERSION 0.1.0
    LANGUAGES CXX CUDA
)

include(GNUInstallDirs)
include(CTest)

if(NOT CMAKE_BUILD_TYPE AND NOT CMAKE_CONFIGURATION_TYPES)
    set(CMAKE_BUILD_TYPE Release CACHE STRING "Build type" FORCE)
endif()

if(NOT DEFINED CMAKE_CUDA_ARCHITECTURES OR "${CMAKE_CUDA_ARCHITECTURES}" STREQUAL "")
    set(CMAKE_CUDA_ARCHITECTURES "120a")
endif()

find_package(CUDAToolkit REQUIRED)

add_library(symon_cuda SHARED
    src/format_io.cpp
    src/vram_arena.cu
    src/codec_kernels.cu
    src/core_kernels.cu
    src/kv_cache.cu
)

target_include_directories(symon_cuda
    PUBLIC
        $<BUILD_INTERFACE:${CMAKE_CURRENT_SOURCE_DIR}/include>
        $<INSTALL_INTERFACE:${CMAKE_INSTALL_INCLUDEDIR}>
)

target_link_libraries(symon_cuda
    PUBLIC
        CUDA::cudart
        CUDA::cublasLt
)

target_compile_features(symon_cuda PUBLIC cxx_std_20)
set_target_properties(symon_cuda PROPERTIES
    VERSION ${PROJECT_VERSION}
    SOVERSION 0
    CUDA_STANDARD 20
    CUDA_STANDARD_REQUIRED YES
    CUDA_SEPARABLE_COMPILATION OFF
    POSITION_INDEPENDENT_CODE ON
)

target_compile_options(symon_cuda PRIVATE
    $<$<COMPILE_LANGUAGE:CUDA>:--expt-relaxed-constexpr;--extra-device-vectorization;-lineinfo>
    $<$<AND:$<COMPILE_LANGUAGE:CXX>,$<CONFIG:Release>>:-O3>
)

add_executable(symon-cuda-bench
    src/symon_cuda_bench.cu
)

target_link_libraries(symon-cuda-bench PRIVATE symon_cuda)
set_target_properties(symon-cuda-bench PROPERTIES
    CUDA_STANDARD 20
    CUDA_STANDARD_REQUIRED YES
)
target_compile_options(symon-cuda-bench PRIVATE
    $<$<COMPILE_LANGUAGE:CUDA>:--expt-relaxed-constexpr;--extra-device-vectorization;-lineinfo>
)

add_executable(symon-cuda-host-test
    src/symon_cuda_host_test.cpp
    src/format_io.cpp
)

target_include_directories(symon-cuda-host-test PRIVATE
    ${CMAKE_CURRENT_SOURCE_DIR}/include
    ${CUDAToolkit_INCLUDE_DIRS}
)
target_compile_features(symon-cuda-host-test PRIVATE cxx_std_20)
target_compile_options(symon-cuda-host-test PRIVATE
    $<$<CONFIG:Release>:-O3>
)

if(BUILD_TESTING)
    add_test(NAME symon_cuda_host_test COMMAND symon-cuda-host-test)
    add_test(NAME symon_cuda_verify COMMAND symon-cuda-bench)
endif()

install(TARGETS symon_cuda symon-cuda-bench
    LIBRARY DESTINATION ${CMAKE_INSTALL_LIBDIR}
    RUNTIME DESTINATION ${CMAKE_INSTALL_BINDIR}
)

install(DIRECTORY include/symon_cuda
    DESTINATION ${CMAKE_INSTALL_INCLUDEDIR}
)
