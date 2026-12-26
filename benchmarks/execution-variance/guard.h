#pragma once
#include <cstdint>

struct Scheduling
{
    std::uint64_t voluntary;
    std::uint64_t involuntary;
};

class SwitchGuard
{
public:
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
