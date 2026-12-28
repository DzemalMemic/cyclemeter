#pragma once
#include <cstdint>

/// A pair of values compared at adjacent boundaries. Checks::snapshot puts the perf switch-ring position
/// in voluntary and zero in involuntary. The native run does not distinguish voluntary from involuntary
/// switches.
struct Scheduling
{
    std::uint64_t voluntary;
    std::uint64_t involuntary;
};

/// Track switch observations at consecutive boundaries to reject a span when the readings change.
class SwitchGuard
{
public:
    /// Save the initial boundary for comparison with the first closing snapshot. Each close supplies the
    /// next baseline, even after a rejected span.
    explicit SwitchGuard(Scheduling initial)
        : previous(initial)
    {
    }

    // A boundary closes one interval and begins the next even after a rejection.
    bool close(Scheduling end)
    {
        const bool quiet = previous.voluntary == end.voluntary && previous.involuntary == end.involuntary;
        previous = end;
        return quiet;
    }

private:
    Scheduling previous;
};
