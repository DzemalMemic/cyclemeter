#pragma once

// Which measurement sources this build may use. CYCLEMETER_FORCE_PORTABLE turns every platform-specific one
// off.

#if defined(__linux__) && !defined(CYCLEMETER_FORCE_PORTABLE)
#define CYCLEMETER_HAS_PERF_EVENTS 1
#else
#define CYCLEMETER_HAS_PERF_EVENTS 0
#endif

#if defined(__x86_64__) && !defined(CYCLEMETER_FORCE_PORTABLE)
#define CYCLEMETER_X86_64 1
#else
#define CYCLEMETER_X86_64 0
#endif

#if defined(__APPLE__) && defined(__aarch64__) && !defined(CYCLEMETER_FORCE_PORTABLE)
#define CYCLEMETER_HAS_MACH_CLOCK 1
#else
#define CYCLEMETER_HAS_MACH_CLOCK 0
#endif

#if defined(__GNUC__)
#define CYCLEMETER_COLD __attribute__((cold, noinline))
#define CYCLEMETER_ALWAYS_INLINE inline __attribute__((always_inline))
#else
#define CYCLEMETER_COLD
#define CYCLEMETER_ALWAYS_INLINE inline
#endif
