#!/bin/bash
# Builds and tests every supported configuration; prints one line per step.
cd "$(dirname "$0")/.." || exit 1
failed=0
# Log one check and record its failure while allowing later checks to run for a complete
# verification summary.
step() {
    local name=$1
    shift
    if "$@" > "verify-logs/$name.log" 2>&1; then
        echo "PASS $name"
    else
        echo "FAIL $name (see verify-logs/$name.log)"
        failed=1
    fi
}
# Configure a Ninja build with the supplied options, build it and run CTest only after the preceding
# stages succeed.
configure_build_test() {
    local dir=$1; shift
    cmake -S . -B "$dir" -G Ninja -DCYCLEMETER_BUILD_TESTS=ON "$@" &&
        cmake --build "$dir" -j4 && ctest --test-dir "$dir" --output-on-failure -j1
}
mkdir -p verify-logs || exit 1
step clang19            configure_build_test build-clang -DCMAKE_CXX_COMPILER=clang++-19 -DCMAKE_CXX_FLAGS=-Werror
step gcc-werror         configure_build_test build-gcc-werror -DCMAKE_CXX_COMPILER=g++ -DCMAKE_CXX_FLAGS=-Werror
step address-undefined  configure_build_test build-asan -DCMAKE_CXX_COMPILER=clang++-19 -DCMAKE_BUILD_TYPE=RelWithDebInfo "-DCMAKE_CXX_FLAGS=-fsanitize=address,undefined -fno-sanitize-recover=all"
step thread-sanitizer   configure_build_test build-tsan -DCMAKE_CXX_COMPILER=clang++-19 -DCMAKE_BUILD_TYPE=RelWithDebInfo -DCMAKE_CXX_FLAGS=-fsanitize=thread
step user-space-reads   env CYCLEMETER_COUNTER_ACCESS=user_space ctest --test-dir build-gcc-werror --output-on-failure -j1
step portable-fallback  configure_build_test build-portable -DCMAKE_CXX_COMPILER=g++ -DCYCLEMETER_FORCE_PORTABLE=ON -DCMAKE_CXX_FLAGS=-Werror
step shared-library     configure_build_test build-shared -DCMAKE_CXX_COMPILER=g++ -DBUILD_SHARED_LIBS=ON
step format-check       bash -c "find include src tests benchmarks examples -name '*.h' -o -name '*.cpp' | xargs clang-format --dry-run --Werror"
# Build the separate package consumer against the installation to check that downstream projects can
# find and link the library.
consumer() {
    rm -rf verify-logs/consumer verify-logs/prefix && mkdir -p verify-logs/consumer &&
    cmake --install build-gcc-werror --prefix "$PWD/verify-logs/prefix" &&
    printf 'cmake_minimum_required(VERSION 3.16)\nproject(consumer CXX)\nfind_package(cyclemeter REQUIRED)\nadd_executable(consumer ../../examples/basic_usage.cpp)\ntarget_link_libraries(consumer PRIVATE cyclemeter::cyclemeter)\n' > verify-logs/consumer/CMakeLists.txt &&
    cmake -S verify-logs/consumer -B verify-logs/consumer/build -G Ninja "-DCMAKE_PREFIX_PATH=$PWD/verify-logs/prefix" &&
    cmake --build verify-logs/consumer/build && ./verify-logs/consumer/build/consumer > /dev/null
}
step installed-package  consumer
# Verify integration as a subdirectory of a C++23 project built with Clang, with marks enabled and disabled.
subdirectory() {
    local marks=$1 dir=verify-logs/subdirectory-$1
    rm -rf "$dir" && mkdir -p "$dir" &&
    cat > "$dir/CMakeLists.txt" <<CMAKE &&
cmake_minimum_required(VERSION 3.16)
project(parent_project CXX)
set(CMAKE_CXX_STANDARD 23)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
if(NOT ENABLE_MARKS)
    set(CYCLEMETER_DISABLE ON)
endif()
add_subdirectory("$PWD" cyclemeter)
add_executable(uses_marks uses_marks.cpp)
target_link_libraries(uses_marks PRIVATE cyclemeter::cyclemeter)
CMAKE
    cat > "$dir/uses_marks.cpp" <<'SOURCE' &&
#include <cyclemeter/cyclemeter.h>
#include <cyclemeter/report.h>

// Exits with the number of regions that recorded a sample.
int main()
{
    {
        CYCLEMETER_SCOPE(marked_block);
    }
    int measured = 0;
    for (const cyclemeter::RegionReport& region : cyclemeter::collect_report().regions)
        measured += region.latency_ns.samples + region.interrupted_samples > 0 ? 1 : 0;
    return measured;
}
SOURCE
    cmake -S "$dir" -B "$dir/build" -G Ninja -DCMAKE_CXX_COMPILER=clang++-19 "-DENABLE_MARKS=$marks" &&
    cmake --build "$dir/build" &&
    { "$dir/build/uses_marks"; local measured=$?; } &&
    if [ "$marks" = ON ]; then [ "$measured" -eq 1 ]; else [ "$measured" -eq 0 ]; fi
}
step as-subdirectory     subdirectory ON
step marks-disabled      subdirectory OFF
echo DONE
exit "$failed"
