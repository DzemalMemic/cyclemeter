// Linux-only helper for the QuickSort and execution variance scheduling studies.
#include <charconv>
#include <chrono>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <string_view>
#include <thread>

#include <linux/sched.h>
#include <linux/sched/types.h>
#include <poll.h>
#include <sched.h>
#include <sys/prctl.h>
#include <sys/syscall.h>
#include <unistd.h>

namespace
{
/// Prints the failing operation via perror and exits with status 2, used by the SMT helper whenever a
/// syscall fails.
[[noreturn]] void fail(const char* operation)
{
    std::perror(operation);
    std::exit(2);
}

/// Create and verify a private Linux core scheduling cookie for the calling thread to study the effect of
/// sibling scheduling constraints.
void isolate()
{
    if (prctl(PR_SCHED_CORE, PR_SCHED_CORE_CREATE, 0UL, PR_SCHED_CORE_SCOPE_THREAD, 0UL) != 0)
        fail("create private core scheduling group");
    unsigned long long cookie = 0;
    if (prctl(PR_SCHED_CORE, PR_SCHED_CORE_GET, 0UL, PR_SCHED_CORE_SCOPE_THREAD, &cookie) != 0)
        fail("read core scheduling group");
    if (!cookie)
        std::exit(2);
}

/// Uses sched_setattr to clamp both the minimum and maximum utilization hints of the current task to the
/// requested value and verifies the kernel accepted both clamps.
void request_utilization(unsigned value)
{
    sched_attr attr{};
    attr.size = sizeof(attr);
    attr.sched_flags = SCHED_FLAG_KEEP_ALL | SCHED_FLAG_UTIL_CLAMP;
    attr.sched_util_min = attr.sched_util_max = value;
    if (syscall(SYS_sched_setattr, 0, &attr, 0) != 0)
        fail("set task utilization clamps");
    if (syscall(SYS_sched_getattr, 0, &attr, sizeof(attr), 0) != 0)
        fail("read task utilization clamps");
    if (attr.sched_util_min != value || attr.sched_util_max != value)
        std::exit(2);
}

/// Pin the competing thread, signal readiness and alternate roughly 800 microseconds of work with rest in a
/// 4 ms period until hangup or the ten-second deadline.
int load(std::string_view cpu)
{
    unsigned id{};
    const auto end = cpu.data() + cpu.size();
    const auto parsed = std::from_chars(cpu.data(), end, id);
    if (parsed.ec != std::errc{} || parsed.ptr != end || id >= CPU_SETSIZE)
        return 2;
    cpu_set_t set;
    CPU_ZERO(&set);
    CPU_SET(id, &set);
    if (sched_setaffinity(0, sizeof(set), &set) != 0)
        fail("pin competitor");
    if (write(STDOUT_FILENO, "1", 1) != 1)
        return 2;

    // The controller owns the only writer. Stop on EOF, even if it exits unexpectedly.
    using Clock = std::chrono::steady_clock;
    using namespace std::chrono_literals;
    pollfd control{STDIN_FILENO, POLLIN, 0};
    const auto deadline = Clock::now() + 10s;
    std::uint64_t state = 1;
    while (Clock::now() < deadline)
    {
        const int ready = poll(&control, 1, 0);
        if (ready < 0)
            fail("poll competitor control");
        if (ready)
            return (control.revents & POLLHUP) ? 0 : 2;
        const auto start = Clock::now();
        do
        {
            for (unsigned i = 0; i < 256; ++i)
                state = state * 6364136223846793005ULL + 1;
            asm volatile("" : "+r"(state));
        } while (Clock::now() < start + 800us);
        std::this_thread::sleep_until(start + 4ms);
    }
    return 2;
}
}  // namespace

/// Run the competitor for the load subcommand. For a study mode, apply any requested isolation or
/// utilization clamp, then exec the requested benchmark. The launcher control requests neither
/// setting.
int main(int argc, char** argv)
{
    if (argc == 3 && std::string_view(argv[1]) == "load")
        return load(argv[2]);
    if (argc != 2 && argc != 7)
        return 2;
    const std::string_view mode = argv[1];
    if (mode == "isolated" || mode == "isolated_high")
        isolate();
    if (mode == "high" || mode == "isolated_high")
        request_utilization(1024);
    else if (mode == "low")
        request_utilization(512);
    else if (mode != "launcher" && mode != "isolated")
        return 2;
    if (argc == 7)
    {
        execl("./native", "./native", argv[2], argv[3], argv[4], argv[5], argv[6],
              static_cast<char*>(nullptr));
        fail("exec native");
    }
    execl("./quicksort", "./quicksort", "compact", static_cast<char*>(nullptr));
    fail("exec QuickSort");
}
