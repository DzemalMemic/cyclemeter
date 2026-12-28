set positional-arguments := true

build_dir := "build"

# List the available recipes when no task is specified so a new checkout can be explored without
# starting a build.
default:
    @just --list

# Configure and build the library, benchmark and examples.
build:
    cmake -S . -B {{build_dir}} -DCYCLEMETER_BUILD_TESTS=OFF
    cmake --build {{build_dir}} -j

# Run the unit tests and the tests of the comparison tool.
test:
    cmake -S . -B {{build_dir}} -DCYCLEMETER_BUILD_TESTS=ON
    cmake --build {{build_dir}} -j
    ctest --test-dir {{build_dir}} --output-on-failure

# Build and test every configuration: both compilers, sanitizers, fallbacks and packaging.
verify:
    bash scripts/verify.sh

# Show what the instrument costs and how accurate it is on this machine.
benchmark: build
    ./{{build_dir}}/benchmarks/cyclemeter_instrument_benchmark

# Run both examples: basic usage, and cache and TLB misses of two memory access patterns.
example: build
    ./{{build_dir}}/examples/cyclemeter_basic_usage
    ./{{build_dir}}/examples/cyclemeter_custom_events

# Compare two JSON reports and fail on a regression; extra arguments go to the tool.
compare baseline candidate *args:
    python3 tools/compare_reports.py "$@"
