#include <cyclemeter/benchmark.h>
#include <cyclemeter/cyclemeter.h>

#include "event_list.h"
#include "registry.h"
#include "thread_context.h"
#include "timestamp.h"

#include <stdexcept>

#if defined(CYCLEMETER_BUILD_COMPILER_HOOKS)
#include "../compiler/instrumentation_abi.h"

#include <new>
#include <type_traits>

namespace
{
struct Invocation
{
    cyclemeter::detail::ThreadContext* thread;
    cyclemeter::Measurement measurement;
};

static_assert(sizeof(Invocation) <= cyclemeter::compiler_detail::state_size);
static_assert(alignof(Invocation) <= cyclemeter::compiler_detail::state_alignment);
static_assert(std::is_trivially_destructible_v<Invocation>);
}  // namespace

extern "C" void cyclemeter_compiler_enter_v2(void* storage, void* region) noexcept
{
    auto* thread = region != nullptr ? cyclemeter::detail::ThreadContext::current() : nullptr;
    ::new (storage) Invocation{thread, thread != nullptr ? thread->begin() : cyclemeter::Measurement{}};
}

extern "C" void cyclemeter_compiler_leave_v2(void* storage, void* region) noexcept
{
    const auto& invocation = *static_cast<const Invocation*>(storage);
    if (invocation.thread == nullptr)
        return;

    // An invocation and all of its ordinary and unwind exits use the same thread context.
    auto& measured_region = *static_cast<cyclemeter::Region*>(region);
    if (invocation.measurement.is_skipped)
        invocation.thread->end_skipped(measured_region);
    else
        invocation.thread->end(measured_region, invocation.measurement,
                               cyclemeter::detail::timestamp_after_block(), 1);
}
#endif

namespace cyclemeter
{
Region& region(std::string_view name) { return detail::Registry::instance().region(name); }

ScopedMeasurement::ScopedMeasurement(Region& region, std::uint32_t measure_one_in)
    : m_region(region)
{
    if (measure_one_in == 0)
        throw std::invalid_argument("cyclemeter: measure_one_in must be at least 1");
    auto* thread = detail::ThreadContext::current();
    m_begin = thread != nullptr ? thread->begin_sampled(region, measure_one_in) : Measurement{};
}

Measurement begin_measurement() noexcept
{
    detail::ThreadContext* thread = detail::ThreadContext::current();
    if (thread == nullptr)
        return Measurement{};  // the thread is shutting down; end_measurement() will drop the sample
    return thread->begin();
}

namespace
{
CYCLEMETER_ALWAYS_INLINE void finish(Region& region, const Measurement& begin, unsigned operations) noexcept
{
    if (begin.is_skipped)
    {
        if (detail::ThreadContext* thread = detail::ThreadContext::current())
            thread->end_skipped(region);
        return;
    }

    // The timestamp comes first so that nothing below counts as latency of the block.
    const std::uint64_t timestamp = detail::timestamp_after_block();
    detail::ThreadContext* thread = detail::ThreadContext::current();
    if (thread == nullptr)
        return;
    thread->end(region, begin, timestamp, operations);
}
}  // namespace

void end_measurement(Region& region, const Measurement& begin) noexcept { finish(region, begin, 1); }

void detail::end_batch(Region& region, const Measurement& begin, unsigned operations) noexcept
{
    finish(region, begin, operations);
}

void configure(const Options& options)
{
    if (options.measure_one_in == 0)
        throw std::invalid_argument("cyclemeter: measure_one_in must be at least 1");
    if (options.count_kernel_mode && !options.kernel_events.empty())
        throw std::invalid_argument(
            "cyclemeter: combined and separate kernel counters are mutually exclusive");

    detail::Registry& registry = detail::Registry::instance();
    registry.choose_counting({detail::EventList(options.events, options.kernel_events),
                              options.count_kernel_mode, options.exact_samples_per_region});
    registry.discard_interrupted_samples(options.discard_interrupted_samples);
    registry.measure_one_in(options.measure_one_in);
}

void reset() { detail::Registry::instance().forget_samples(); }
}  // namespace cyclemeter
