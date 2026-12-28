#include <cyclemeter/cyclemeter.h>
#include <cyclemeter/report.h>

#include <cstdint>
#include <iostream>

/// Request cycles and instructions, run a volatile recurrence in 256 scopes and print JSON so a caller can
/// inspect backend availability and coverage.
int main()
{
    cyclemeter::Options options;
    options.events = {cyclemeter::HardwareEvent::cycles, cyclemeter::HardwareEvent::instructions};
    cyclemeter::configure(options);
    volatile std::uint64_t value = 1;
    for (unsigned sample = 0; sample < 256; ++sample)
    {
        CYCLEMETER_SCOPE(probe);
        for (unsigned iteration = 0; iteration < 128; ++iteration)
            value = value * 1664525 + 1013904223;
    }
    cyclemeter::write_json_report(std::cout, cyclemeter::collect_report());
}
