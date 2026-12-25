#include "../compiler/instrumentation_abi.h"

#include <cyclemeter/cyclemeter.h>

extern "C" void* cyclemeter_compiler_resolve_v2(void** cache, const char* label,
                                                unsigned long long length) noexcept
{
    try
    {
        auto* region = &cyclemeter::region({label, static_cast<std::size_t>(length)});
        // Concurrent first callers resolve to the same permanent registry entry.
        __atomic_store_n(cache, static_cast<void*>(region), __ATOMIC_RELEASE);
        return region;
    }
    catch (...)
    {
        // Leave the cache empty so a later call can retry registration.
        return nullptr;
    }
}
