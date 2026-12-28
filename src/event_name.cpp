#include <cyclemeter/report.h>

namespace cyclemeter
{
/// Translate the public event enum to stable report keys, returning an explicit unknown label for an
/// unrecognized value.
std::string_view name_of(HardwareEvent event) noexcept
{
    switch (event)
    {
        case HardwareEvent::ref_cycles:
            return "ref_cycles";
        case HardwareEvent::cycles:
            return "cycles";
        case HardwareEvent::instructions:
            return "instructions";
        case HardwareEvent::branches:
            return "branches";
        case HardwareEvent::branch_misses:
            return "branch_misses";
        case HardwareEvent::cache_references:
            return "cache_references";
        case HardwareEvent::cache_misses:
            return "cache_misses";
        case HardwareEvent::l1_data_misses:
            return "l1_data_misses";
        case HardwareEvent::l1_instruction_misses:
            return "l1_instruction_misses";
        case HardwareEvent::data_tlb_misses:
            return "data_tlb_misses";
        case HardwareEvent::instruction_tlb_misses:
            return "instruction_tlb_misses";
        case HardwareEvent::frontend_stall_cycles:
            return "frontend_stall_cycles";
    }
    return "unknown";
}
}  // namespace cyclemeter
