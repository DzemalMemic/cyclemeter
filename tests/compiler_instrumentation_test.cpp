#include <cyclemeter/compiler.h>
#include <cyclemeter/cyclemeter.h>
#include <cyclemeter/report.h>

#include <array>
#include <atomic>
#include <cstdint>
#include <cstdlib>
#include <iostream>
#include <stdexcept>
#include <string_view>
#include <thread>

namespace
{
/// Simple test assertion helper that prints the failure description to stderr and terminates the process
/// with a nonzero exit code when the condition is false.
void require(bool condition, const char* description)
{
    if (!condition)
    {
        std::cerr << description << '\n';
        std::exit(1);
    }
}

/// Read all_latency_ns for the named region, including valid discarded times, or return zero for an absent
/// region. This exposes completed calls to the test.
std::uint64_t samples(std::string_view name)
{
    for (const auto& region : cyclemeter::collect_report().regions)
        if (region.name == name)
            return region.all_latency_ns.samples;
    return 0;
}

/// Instrumented test subject with an early void return and a mutating path, used to confirm both exit edges
/// close the scope exactly once.
CYCLEMETER_FUNCTION("early_void_return")
void early_void_return(bool early, int& side_effect)
{
    if (early)
        return;
    ++side_effect;
}

/// Return-expression helper that asserts the enclosing evaluated_return scope is still open while the
/// return value is being evaluated inside it.
int return_expression(int& counter)
{
    require(samples("evaluated_return") == 0, "scope closed before return expression completed");
    return ++counter;
}

/// Local RAII probe used inside evaluated_return to check that automatic destruction at function exit still
/// happens inside the measured scope.
struct DestructionProbe
{
    /// Destructor that asserts the surrounding evaluated_return scope is still open when the local probe is
    /// destroyed at the end of the function body.
    ~DestructionProbe()
    {
        require(samples("evaluated_return") == 0, "scope closed before local destruction");
    }
};

/// Instrumented function with an early-return branch and a normal branch that constructs a DestructionProbe
/// before returning a counter expression, used to verify scope ordering around returns and local
/// destruction.
CYCLEMETER_FUNCTION("evaluated_return")
int evaluated_return(int& counter, bool early)
{
    if (early)
        return -1;
    const DestructionProbe probe;
    return return_expression(counter);
}

/// Abstract polymorphic base used to verify that instrumentation fires on virtual overrides reached through
/// an unknown dynamic type.
struct Base
{
    /// Give the virtual dispatch fixture a virtual destructor to support deletion through a base pointer.
    virtual ~Base() = default;
    /// Pure virtual worker overridden by derived test classes to produce a value the dispatch harness can
    /// compare against an expected result.
    virtual int work(int value) = 0;
};

/// Final Base override used by the test to exercise instrumentation of virtual dispatch resolved at run
/// time.
struct Derived final : Base
{
    /// Instrumented virtual override that returns value times three plus one, producing one sample per
    /// dispatch through a Base reference.
    CYCLEMETER_FUNCTION("Derived::work")
    int work(int value) override { return value * 3 + 1; }
};

/// Call work through a base reference with optimizations disabled here to exercise the virtual dispatch
/// path.
[[clang::optnone]] int dispatch_through_base(Base& object, int value) { return object.work(value); }

/// Increment a shared counter at both ends of object lifetime so the test can compare the observed side
/// effects with constructor and destructor samples.
struct Counted
{
    int& count;
    /// Store the counter reference and increment it inside the annotated constructor to expose the
    /// construction step to the test.
    CYCLEMETER_FUNCTION("Counted::constructor")
    explicit Counted(int& value)
        : count(value)
    {
        ++count;
    }
    /// Increment the same counter on scope exit so the test can verify destruction alongside the recorded
    /// destructor sample.
    CYCLEMETER_FUNCTION("Counted::destructor")
    ~Counted() { ++count; }
};

/// Always-inline helper used to confirm that every inlined call site still produces its own instrumentation
/// sample after the pass runs.
CYCLEMETER_FUNCTION("inlined_add")
[[gnu::always_inline]] inline int inlined_add(int left, int right) { return left + right; }

/// Noinline helper that throws an expected runtime_error, used to drive an unwind out of its instrumented
/// caller.
[[gnu::noinline]] void throw_from_callee() { throw std::runtime_error("expected"); }

/// Instrumented caller that invokes the throwing helper so the test can confirm the leave hook fires on an
/// unwind exit edge.
CYCLEMETER_FUNCTION("unwind")
void unwind() { throw_from_callee(); }

/// Noinline instrumented no-op function invoked from several threads to exercise the resolver cache race on
/// first call.
CYCLEMETER_FUNCTION("concurrent_region")
[[gnu::noinline]] void concurrent_region() {}

/// Launches four workers that synchronize on atomics before racing into concurrent_region, then verifies
/// the recorded sample count after joins and that two more main-thread calls reuse the cached region.
void check_concurrent_region()
{
    std::array<std::thread, 4> workers;
    std::atomic<std::size_t> ready{0};
    std::atomic<bool> start{false};
    for (auto& worker : workers)
    {
        // Signal readiness and wait for the shared start flag so several workers can race on the first
        // annotated call.
        worker = std::thread(
            [&]
            {
                ready.fetch_add(1, std::memory_order_release);
                while (!start.load(std::memory_order_acquire))
                    std::this_thread::yield();
                concurrent_region();
            });
    }
    while (ready.load(std::memory_order_acquire) != workers.size())
        std::this_thread::yield();
    start.store(true, std::memory_order_release);
    for (auto& worker : workers)
        worker.join();

    require(samples("concurrent_region") == workers.size(), "worker samples did not survive thread exit");
    concurrent_region();
    concurrent_region();
    require(samples("concurrent_region") == workers.size() + 2,
            "cached region lost samples on the main thread");
}
}  // namespace

/// Disable hardware events and check the instrumented paths using per-region sample counts and the final
/// region count.
int main()
{
    cyclemeter::Options options;
    options.events.clear();
    cyclemeter::configure(options);

    int counter = 0;
    early_void_return(true, counter);
    early_void_return(false, counter);
    require(counter == 1, "early return changed the side effect");
    require(evaluated_return(counter, false) == 2 && counter == 2, "return expression changed");
    require(evaluated_return(counter, true) == -1 && counter == 2, "early value return changed");

    Derived derived;
    require(dispatch_through_base(derived, 7) == 22, "virtual dispatch changed");
    {
        const Counted object(counter);
        require(counter == 3, "implicit construction changed");
    }
    require(counter == 4, "implicit destruction changed");
    require(inlined_add(1, 2) == 3 && inlined_add(10, 20) == 30, "inlined calls changed");

    bool caught = false;
    try
    {
        unwind();
    }
    catch (const std::runtime_error& error)
    {
        caught = std::string_view(error.what()) == "expected";
    }
    require(caught, "exception did not propagate");
    require(samples("unwind") == 1, "unwind did not close its scope exactly once");

    require(samples("early_void_return") == 2, "early and ordinary returns each need a sample");
    require(samples("evaluated_return") == 2, "each value return needs one completed sample");
    require(samples("Derived::work") == 1, "virtual override needs one sample");
    require(samples("Counted::constructor") == 1, "implicit constructor needs one sample");
    require(samples("Counted::destructor") == 1, "implicit destructor needs one sample");
    require(samples("inlined_add") == 2, "the two inlined calls each need a sample");
    check_concurrent_region();
    require(cyclemeter::collect_report().regions.size() == 8, "unselected function produced a region");
}
