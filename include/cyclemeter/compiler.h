#pragma once

/// Measures an annotated function when compiled with the Cyclemeter LLVM pass.
/// The label is a nonempty string literal. Without the pass this adds no runtime calls.
#if defined(__clang__) && !defined(CYCLEMETER_DISABLED)
#define CYCLEMETER_FUNCTION(label) [[clang::annotate("cyclemeter.function:" label)]]
#else
#define CYCLEMETER_FUNCTION(label)
#endif
