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
/// Store the measuring worker and start state together in the compiler's per-invocation storage so every
/// exit closes the right frame.
struct Invocation
{
    cyclemeter::detail::ThreadContext* thread;
    cyclemeter::Measurement measurement;
};

static_assert(sizeof(Invocation) <= cyclemeter::compiler_detail::state_size);
static_assert(alignof(Invocation) <= cyclemeter::compiler_detail::state_alignment);
static_assert(std::is_trivially_destructible_v<Invocation>);
}  // namespace

/// Construct the invocation in caller-provided storage. An unresolved region leaves an inactive frame that
/// can exit safely.
extern "C" void cyclemeter_compiler_enter_v2(void* storage, void* region) noexcept
{
    auto* thread = region != nullptr ? cyclemeter::detail::ThreadContext::current() : nullptr;
    ::new (storage) Invocation{thread, thread != nullptr ? thread->begin() : cyclemeter::Measurement{}};
}

/// Recover the saved worker and route ordinary and unwind exits through the same skipped or measured
/// completion path.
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
/// Intern the label in the process registry so independent call sites can pool observations under one
/// permanent index.
Region& region(std::string_view name) { return detail::Registry::instance().region(name); }

/// Initialize the calling worker and reserve its table before timing. Skip setup if that worker has already
/// shut down.
void prepare_region(Region& region) noexcept
{
    if (auto* thread = detail::ThreadContext::current())
        thread->prepare_region(region);
}

/// Reject a zero interval before touching the worker, then use the region's own countdown to apply the
/// local sampling policy.
ScopedMeasurement::ScopedMeasurement(Region& region, std::uint32_t measure_one_in)
    : m_region(region)
{
    if (measure_one_in == 0)
        throw std::invalid_argument("cyclemeter: measure_one_in must be at least 1");
    auto* thread = detail::ThreadContext::current();
    m_begin = thread != nullptr ? thread->begin_sampled(region, measure_one_in) : Measurement{};
}

/// Keep the owner, region table, sampling countdown and bounded queue together for one recorder's lifetime.
struct DeferredRecorder::State
{
    detail::ThreadContext& owner;
    detail::RegionSamples& samples;
    const std::uint32_t interval;
    std::uint64_t remaining;
    /// Capture the filtering choice with the raw sample so a later configuration change cannot alter the
    /// pending observation.
    struct Entry
    {
        detail::Sample sample;
        bool discard_interrupted;
    };
    std::vector<Entry> buffer;
    std::size_t count = 0;
    std::size_t head = 0;
    std::uint64_t generation = 0;
    Measurement begin{};
};

/// Use a single pending slot to postpone publication until the next call or explicit flush.
DeferredRecorder::DeferredRecorder(Region& region, std::uint32_t measure_one_in)
    : DeferredRecorder(region, measure_one_in, 1)
{
}

/// Bind the recorder to this worker's stable table and allocate every queue slot before entering the hot
/// loop.
DeferredRecorder::DeferredRecorder(Region& region, std::uint32_t measure_one_in, std::size_t capacity)
{
    if (!measure_one_in || !capacity)
        throw std::invalid_argument("cyclemeter: sampling interval and capacity must be positive");
    auto* thread = detail::ThreadContext::current();
    if (!thread)
        throw std::logic_error("cyclemeter: measuring thread is shutting down");
    // Samples live in individually allocated tables, stable across resets and region registration.
    m_state.reset(new State{*thread, thread->samples_for(region), measure_one_in,
                            thread->executions_to_skip_next(measure_one_in),
                            std::vector<State::Entry>(capacity)});
}

/// Drain the owner's remaining observations before the state object releases the buffer.
DeferredRecorder::~DeferredRecorder() { flush(); }

/// Request a drain large enough for every buffered entry so the owner can expose a complete final snapshot.
void DeferredRecorder::flush() noexcept { drain(m_state->buffer.size()); }

/// Publish entries in FIFO order up to the limit. Ignore foreign callers and abandon stale generations
/// before touching statistics.
void DeferredRecorder::drain(std::size_t limit) noexcept
{
    State& state = *m_state;
    auto* thread = detail::ThreadContext::of_calling_thread();
    if (thread != &state.owner || !state.count)
        return;
    thread->follow_resets();
    // Never carry a buffered sample across reset or fork. A later reset hides this generation
    // from collectors, even if it races publication. Do not follow resets again in publish().
    if (thread->samples_generation() != state.generation)
        state.count = 0;
    while (state.count && limit)
    {
        const auto& entry = state.buffer[state.head];
        thread->publish(state.samples, entry.sample, entry.discard_interrupted);
        if (++state.head == state.buffer.size())
            state.head = 0;
        --state.count;
        --limit;
    }
}

/// Check leaf and thread ownership before user code runs. A full queue drains one entry even when this call
/// will be skipped.
bool DeferredRecorder::start()
{
    State& state = *m_state;
    auto* thread = detail::ThreadContext::of_calling_thread();
    if (thread != &state.owner || thread->m_open_measurements)
        throw std::logic_error(
            "cyclemeter: deferred measurement requires its owning thread and a leaf block");
    // Drain before sampling so even a skipped invocation can make the oldest entry visible.
    if (state.count == state.buffer.size())
        drain(1);
    thread->follow_resets();
    if (state.remaining)
    {
        --state.remaining;
        state.samples.skipped.add(1);
        return false;
    }
    ++thread->m_open_measurements;
    const auto generation = thread->samples_generation();
    if (state.generation != generation)
    {
        state.count = 0;
        state.generation = generation;
    }
    state.begin.disturbances = thread->m_disturbances;
    state.begin.completed_measurements = thread->m_completed_measurements;
    state.begin.skipped_measurements = thread->m_skipped_measurements;
    detail::capture_before_block(thread->counters(), state.begin);
    return true;
}

/// Capture the exit before queue bookkeeping. Mark failed or nested work incomplete and draw the gap for
/// the next selection.
void DeferredRecorder::finish(bool completed) noexcept
{
    const auto end = detail::timestamp_after_block();
    State& state = *m_state;
    auto& thread = state.owner;
    auto tail = state.head + state.count;
    if (tail >= state.buffer.size())
        tail -= state.buffer.size();
    auto& entry = state.buffer[tail];
    auto& sample = entry.sample;
    sample = detail::capture_after_block(state.begin, end, thread.counters());
    sample.instrument_disturbed = state.begin.disturbances != thread.m_disturbances;
    if (!completed || state.begin.completed_measurements != thread.m_completed_measurements ||
        state.begin.skipped_measurements != thread.m_skipped_measurements)
        sample.operations_per_sample = 0;
    // Changes to filtering between capture and flush must not reclassify this observation.
    entry.discard_interrupted = thread.m_registry.discards_interrupted_samples();
    --thread.m_open_measurements;
    ++state.count;
    state.remaining = thread.executions_to_skip_next(state.interval);
}

/// Obtain the calling thread's context lazily. During teardown return an inert starting state to avoid
/// rebuilding thread-local data.
Measurement begin_measurement() noexcept
{
    detail::ThreadContext* thread = detail::ThreadContext::current();
    if (thread == nullptr)
        return Measurement{};  // the thread is shutting down; end_measurement() will drop the sample
    return thread->begin();
}

namespace
{
/// Handle skips without a closing clock read. For measured work, timestamp before looking up the worker to
/// exclude lookup time.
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
    // An ordinary scope supplies one operation. A failed selected batch supplies zero so that
    // the observation can retain diagnostics without contributing a partial batch to the mean.
    thread->end(region, begin, timestamp, operations);
}
}  // namespace

/// Close an ordinary single-operation window using the common logic for skips, correction and recording.
void end_measurement(Region& region, const Measurement& begin) noexcept { finish(region, begin, 1); }

/// Forward the operation count to the same exit path as ordinary scopes so incomplete batches retain their
/// diagnostics.
void detail::end_batch(Region& region, const Measurement& begin, unsigned operations) noexcept
{
    finish(region, begin, operations);
}

/// Validate the entire counting layout before publishing the mutable sampling and filtering settings to
/// workers.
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

/// Clear finished-worker samples and coverage, then advance the registry generation. Live workers clear
/// their own stale tables when they adopt that generation. Lifetime thread counts survive.
void reset() { detail::Registry::instance().forget_samples(); }
}  // namespace cyclemeter
