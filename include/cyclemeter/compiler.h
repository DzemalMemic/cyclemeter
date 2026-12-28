#pragma once

/// Measures an annotated function when compiled with the Cyclemeter LLVM pass.
/// The label is a nonempty string literal. Without the pass this adds no runtime calls.
#if defined(__clang__) && !defined(CYCLEMETER_DISABLED)
/// Mark this function with a label that the optional LLVM pass can turn into a shared measurement region.
#define CYCLEMETER_FUNCTION(label) [[clang::annotate("cyclemeter.function:" label)]]
#else
/// Leave the definition unannotated when the compiler cannot consume the marker or instrumentation is
/// disabled.
#define CYCLEMETER_FUNCTION(label)
#endif
