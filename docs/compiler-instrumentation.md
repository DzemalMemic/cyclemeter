# Compiler-assisted function instrumentation

Cyclemeter can insert measurements around selected C++ functions using a Clang LLVM pass.
The pass is opt-in and uses the same measurements, region names, and reporting API as
`CYCLEMETER_SCOPE`.

## Build the pass

Use a matching **Clang and shared LLVM 20 or 21** installation on Linux or macOS. Use the
compiler, LLVM CMake package, and native architecture from that installation.

```sh
cmake -S . -B build -G Ninja -DCMAKE_BUILD_TYPE=Release \
  -DCMAKE_CXX_COMPILER="$(llvm-config --bindir)/clang++" \
  -DLLVM_DIR="$(llvm-config --cmakedir)" \
  -DCYCLEMETER_BUILD_LLVM_PASS=ON
cmake --build build
./build/examples/cyclemeter_compiler_example
```

Use the versioned `llvm-config` when the system has several LLVM installations. If CMake
defaults to a different architecture on macOS, specify the compiler's native architecture
with `CMAKE_OSX_ARCHITECTURES`.

For a project that includes Cyclemeter as a CMake subdirectory, configure with
`-DCYCLEMETER_BUILD_LLVM_PASS=ON` and enable the pass for the target that defines the selected
functions. The helper also links the runtime.

```cmake
add_subdirectory(third_party/cyclemeter)
add_executable(parser parser.cpp)
cyclemeter_enable_compiler_instrumentation(parser)
```

## Select a function

Place `CYCLEMETER_FUNCTION` before the function definition and give it a nonempty string literal.

```cpp
#include <cyclemeter/compiler.h>

int convert(int value);

CYCLEMETER_FUNCTION("parse_field")
int parse_field(int value)
{
    if (value < 0)
        return 0;
    return convert(value);
}
```

Collect results with `cyclemeter::collect_report()` from `<cyclemeter/report.h>`. Use distinct
labels to get distinct regions. Unselected callees do not get their own regions. Their work
contributes to the caller's measured invocation. Selected callees get their own measurements,
with Cyclemeter's usual nested instrumentation accounting.

The pass inserts the scope before LLVM's ordinary inlining pipeline. Calls that are later
inlined retain their measurement. Constant evaluation and source constructs with no runtime
function body produce no measurements. A virtual call measures the selected implementation that
runs. Clang can lower constructors and destructors to multiple ABI entry points. A compiler
wrapper that forwards to the same selected source body does not add a second sample.

The pass places the exit hook after the return expression and local cleanup in
the LLVM IR, including early and void returns. The compiler can still move or
remove pure operations during optimization. The overhead benchmark uses
register dependencies and compiler barriers to keep its arithmetic inside
the measured boundaries. C++ exception unwinding also closes the active
measurement. The [eligibility check](../compiler/instrumentation_pass.cpp) rejects
pre-split coroutines, naked functions, `noreturn`, `speculatable` and
`returns_twice` functions, and functions LLVM knows only read memory
(including `pure` or `const`). A `musttail` call or a call that can return
twice inside the function also prevents instrumentation. An unsupported
annotated body produces a compiler diagnostic. Do not jump over a measured frame with `longjmp` or
apply instrumentation to callbacks used by Cyclemeter itself. `CYCLEMETER_DISABLE=ON` disables
the opt-in target instrumentation along with the manual macros.

## Clock and link-time optimization

On Apple Silicon the latency clock uses `mach_continuous_time`. Cyclemeter
keeps native ticks during measurement and converts them with the Mach timebase
when producing the report. A forced-portable build uses `std::chrono::steady_clock`.
Reports identify the clock in `timestamp_source`. Compare reports made with
the same timestamp source.

A Release build with `-DCMAKE_INTERPROCEDURAL_OPTIMIZATION=ON` lets the
compiler inline runtime calls at link time. On the M4, two benchmark series
measured 18.20 ns and 17.97 ns of added compiler scope overhead with every
invocation measured. The [benchmark results](benchmarks/compiler-instrumentation/README.md)
include the comparison with manual instrumentation.

## Test and benchmark

Configure with `-DCYCLEMETER_BUILD_TESTS=ON` and run
`ctest --test-dir build -R compiler_instrumentation --output-on-failure` for the optimized
integration test.

```sh
python3 benchmarks/compiler_instrumentation.py build --output results.json
```

The script runs the same optimized workload without instrumentation, with a manual scope,
and with a compiler-inserted scope. Each round includes a second manual run for A/A noise.
Use `--perf` on Linux to add whole-process user-mode cycles and instructions when PMU access
is available. [Recorded measurements and raw repetitions](benchmarks/compiler-instrumentation/README.md)
include the host, toolchain, and interval for each comparison.
