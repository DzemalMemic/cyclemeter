#pragma once

// The pass emits stack storage for the private runtime object. Keep the versioned
// hook names and the storage layout in sync if this interface changes.
namespace cyclemeter::compiler_detail
{
inline constexpr unsigned state_size = 128;
inline constexpr unsigned state_alignment = 16;
}  // namespace cyclemeter::compiler_detail

/// Declares the versioned runtime hook called on cache misses that resolves a label of the given length to
/// a region pointer and publishes it into the cache for later callers.
extern "C" void* cyclemeter_compiler_resolve_v2(void** cache, const char* label,
                                                unsigned long long length) noexcept;
/// Declares the versioned runtime hook invoked at function entry to open a timing scope using
/// caller-allocated stack state bound to the resolved region.
extern "C" void cyclemeter_compiler_enter_v2(void* storage, void* region) noexcept;
/// Declares the versioned leave hook used by the pass to close the scope at each exit point LLVM
/// enumerates.
extern "C" void cyclemeter_compiler_leave_v2(void* storage, void* region) noexcept;
