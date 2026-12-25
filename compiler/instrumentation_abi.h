#pragma once

// The pass emits stack storage for the private runtime object. Keep the versioned
// hook names and the storage layout in sync if this interface changes.
namespace cyclemeter::compiler_detail
{
inline constexpr unsigned state_size = 128;
inline constexpr unsigned state_alignment = 16;
}  // namespace cyclemeter::compiler_detail

extern "C" void* cyclemeter_compiler_resolve_v2(void** cache, const char* label,
                                                unsigned long long length) noexcept;
extern "C" void cyclemeter_compiler_enter_v2(void* storage, void* region) noexcept;
extern "C" void cyclemeter_compiler_leave_v2(void* storage, void* region) noexcept;
