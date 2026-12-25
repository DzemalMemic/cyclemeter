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
void require(bool condition, const char* description)
{
    if (!condition)
    {
        std::cerr << description << '\n';
        std::exit(1);
    }
}

std::uint64_t samples(std::string_view name)
{
    for (const auto& region : cyclemeter::collect_report().regions)
        if (region.name == name)
            return region.all_latency_ns.samples;
    return 0;
}

CYCLEMETER_FUNCTION("early_void_return")
void early_void_return(bool early, int& side_effect)
{
    if (early)
        return;
    ++side_effect;
}

int return_expression(int& counter)
{
    require(samples("evaluated_return") == 0, "scope closed before return expression completed");
    return ++counter;
}

struct DestructionProbe
{
    ~DestructionProbe()
    {
        require(samples("evaluated_return") == 0, "scope closed before local destruction");
    }
};

CYCLEMETER_FUNCTION("evaluated_return")
int evaluated_return(int& counter, bool early)
{
    if (early)
        return -1;
    const DestructionProbe probe;
    return return_expression(counter);
}

struct Base
{
    virtual ~Base() = default;
    virtual int work(int value) = 0;
};

struct Derived final : Base
{
    CYCLEMETER_FUNCTION("Derived::work")
    int work(int value) override { return value * 3 + 1; }
};

[[clang::optnone]] int dispatch_through_base(Base& object, int value) { return object.work(value); }

struct Counted
{
    int& count;
    CYCLEMETER_FUNCTION("Counted::constructor")
    explicit Counted(int& value)
        : count(value)
    {
        ++count;
    }
    CYCLEMETER_FUNCTION("Counted::destructor")
    ~Counted() { ++count; }
};

CYCLEMETER_FUNCTION("inlined_add")
[[gnu::always_inline]] inline int inlined_add(int left, int right) { return left + right; }

[[gnu::noinline]] void throw_from_callee() { throw std::runtime_error("expected"); }

CYCLEMETER_FUNCTION("unwind")
void unwind() { throw_from_callee(); }

CYCLEMETER_FUNCTION("concurrent_region")
[[gnu::noinline]] void concurrent_region() {}

void check_concurrent_region()
{
    std::array<std::thread, 4> workers;
    std::atomic<std::size_t> ready{0};
    std::atomic<bool> start{false};
    for (auto& worker : workers)
    {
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
