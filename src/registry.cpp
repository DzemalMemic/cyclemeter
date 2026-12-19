#include "registry.h"

#include "thread_context.h"

#include <cyclemeter/cyclemeter.h>

#include <algorithm>
#include <stdexcept>

#if defined(__unix__) || defined(__APPLE__)
#define CYCLEMETER_HAS_FORK 1
#include <pthread.h>
#else
#define CYCLEMETER_HAS_FORK 0
#endif

namespace cyclemeter::detail
{
namespace
{
bool has_no_counters(const ThreadContext& thread) noexcept
{
    return thread.counters().access() == CounterAccess::unavailable;
}
}  // namespace

Registry& Registry::instance() noexcept
{
    // Never destroyed: threads may still be measuring while static objects are torn down.
    static Registry* const registry = new Registry;
    return *registry;
}

Registry::Registry()
    : m_counting{EventList(Options{}.events), Options{}.count_kernel_mode}
{
    m_regions.emplace_back("(instrument calibration)", 0);
    m_regions.emplace_back("(instrument calibration, enclosing block)", 1);
#if CYCLEMETER_HAS_FORK
    pthread_atfork(&Registry::lock_before_fork, &Registry::unlock_in_parent_after_fork,
                   &Registry::continue_in_forked_child);
#endif
}

void Registry::lock_before_fork() noexcept { instance().m_mutex.lock(); }

void Registry::unlock_in_parent_after_fork() noexcept { instance().m_mutex.unlock(); }

void Registry::continue_in_forked_child() noexcept
{
    Registry& registry = instance();

    // The other threads do not exist here, but their counters were inherited and still count them.
    for (ThreadContext* thread : registry.m_threads)
        thread->counters().abandon_after_fork();

    // What the parent measured stays the parent's: the child reports only its own samples.
    ThreadContext* const forking_thread = ThreadContext::of_calling_thread();
    const bool forking_thread_measures = std::find(registry.m_threads.begin(), registry.m_threads.end(),
                                                   forking_thread) != registry.m_threads.end();
    registry.m_threads.clear();
    if (forking_thread_measures)
        registry.m_threads.push_back(forking_thread);
    registry.m_finished_threads = ThreadCounts{};
    registry.m_finished_worker_counters.clear();
    registry.m_instrument_profile.reset();
    registry.m_samples_of_finished_threads.clear();
    registry.m_samples_generation.fetch_add(1, std::memory_order_relaxed);
    const CountingChoice counting = registry.m_counting;
    registry.m_mutex.unlock();

    if (forking_thread_measures)
    {
        forking_thread->continue_in_forked_child(counting);
        const auto guard = registry.lock();
        registry.m_instrument_profile = forking_thread->instrument_profile();
    }
}

Region& Registry::region(std::string_view name)
{
    const auto guard = lock();
    const auto known = m_region_by_name.find(name);
    if (known != m_region_by_name.end())
        return *known->second;

    Region& created = m_regions.emplace_back(std::string(name), m_regions.size());
    m_region_by_name.emplace(created.name(), &created);

    // Creating a region is not the work of whatever block the caller happens to be measuring.
    if (ThreadContext* caller = ThreadContext::of_calling_thread())
        caller->disturb_open_measurements();
    return created;
}

void Registry::choose_counting(const CountingChoice& choice)
{
    const auto guard = lock();
    if (m_counting_is_final && choice != m_counting)
    {
        throw std::logic_error(
            "cyclemeter: events, kernel mode and exact sample limit cannot change after measurement starts");
    }
    m_counting = choice;
}

CountingChoice Registry::counting_for_measuring_thread()
{
    const auto guard = lock();
    m_counting_is_final = true;
    return m_counting;
}

CountingChoice Registry::counting()
{
    const auto guard = lock();
    return m_counting;
}

void Registry::attach(ThreadContext& thread)
{
    const auto guard = lock();
    thread.m_worker_id = m_next_worker_id++;
    m_threads.push_back(&thread);
    if (!m_instrument_profile)
        m_instrument_profile = thread.instrument_profile();
}

void Registry::detach(ThreadContext& thread) noexcept
{
    const auto guard = lock();
    m_threads.erase(std::remove(m_threads.begin(), m_threads.end(), &thread), m_threads.end());
    m_finished_threads.measured += 1;
    m_finished_threads.without_counters += has_no_counters(thread) ? 1 : 0;
    if (thread.samples_generation() == samples_generation())
    {
        merge_samples(thread.samples(), m_samples_of_finished_threads);
        m_finished_worker_counters.push_back(
            thread.worker_counter_report(m_counting.events, samples_generation()));
    }
}

std::vector<RegionTotals> Registry::merged_samples(std::vector<WorkerCounterReport>& workers)
{
    const auto guard = lock();

    workers = m_finished_worker_counters;
    workers.reserve(workers.size() + m_threads.size());
    SamplesByRegion merged;
    merge_samples(m_samples_of_finished_threads, merged);
    for (const ThreadContext* thread : m_threads)
    {
        workers.push_back(thread->worker_counter_report(m_counting.events, samples_generation()));
        // A thread that has not recorded since the last reset still holds samples from before it.
        if (thread->samples_generation() == samples_generation())
            merge_samples(thread->samples(), merged);
    }
    merged.resize(m_regions.size());

    std::vector<RegionTotals> totals;
    for (const Region& region : m_regions)
    {
        if (region.index() < kCalibrationRegionCount)
            continue;
        std::unique_ptr<RegionSamples>& samples = merged[region.index()];
        totals.push_back(
            {region.name(), samples != nullptr ? std::move(samples) : std::make_unique<RegionSamples>()});
    }
    return totals;
}

void Registry::forget_samples()
{
    const auto guard = lock();
    m_samples_of_finished_threads.clear();
    m_finished_worker_counters.clear();
    m_samples_generation.fetch_add(1, std::memory_order_relaxed);
}

std::optional<InstrumentProfile> Registry::instrument_profile()
{
    const auto guard = lock();
    return m_instrument_profile;
}

ThreadCounts Registry::thread_counts()
{
    const auto guard = lock();
    ThreadCounts counts = m_finished_threads;
    counts.measured += m_threads.size();
    counts.without_counters += static_cast<std::uint64_t>(
        std::count_if(m_threads.begin(), m_threads.end(),
                      [](const ThreadContext* thread) { return has_no_counters(*thread); }));
    return counts;
}
}  // namespace cyclemeter::detail
