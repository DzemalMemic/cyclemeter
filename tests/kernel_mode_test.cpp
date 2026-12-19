// A process of its own: whether threads count the kernel is final after the first measurement, so this
// choice cannot share a test binary with tests that count user mode only.
#include "support.h"

#include <cyclemeter/cyclemeter.h>
#include <cyclemeter/report.h>

#include <gtest/gtest.h>

#include <stdexcept>

#define SKIP_WHEN_THE_KERNEL_REFUSES_TO_BE_COUNTED()   \
    if (!::cyclemeter::test::kernel_mode_is_counted()) \
    GTEST_SKIP() << "this process may not count kernel mode (perf_event_paranoid)"

namespace cyclemeter::test
{
/// The report knows what the counters cover only once a thread has measured.
bool kernel_mode_is_counted()
{
    measure_spin("kernel.counter_probe", 1, 1);
    return collect_report().environment.kernel_mode_counted;
}

namespace
{
constexpr int kSystemCalls = 20;

/// More than the block executes in user mode, and far less than the kernel needs for its system calls.
constexpr double kInstructionsOnlyTheKernelCanAdd = 1'000.0;

class KernelModeTest : public ::testing::Test
{
protected:
    static void SetUpTestSuite()
    {
        Options options;
        options.count_kernel_mode = true;
        configure(options);
    }
};

TEST_F(KernelModeTest, ReportSaysThatKernelModeWasChosen)
{
    measure_spin("kernel.chosen", 10, 10);

    EXPECT_TRUE(collect_report().environment.kernel_mode_requested);
}

TEST_F(KernelModeTest, WorkOfTheKernelIsCounted)
{
    SKIP_WITHOUT_HARDWARE_COUNTERS();
    SKIP_WHEN_THE_KERNEL_REFUSES_TO_BE_COUNTED();
    Region& block = region("kernel.system_calls");

    for (int sample = 0; sample < 200; ++sample)
    {
        const ScopedMeasurement measurement(block);
        make_system_calls(kSystemCalls);
    }

    EXPECT_GT(measured("kernel.system_calls").event(HardwareEvent::instructions).minimum,
              kInstructionsOnlyTheKernelCanAdd);
}

TEST_F(KernelModeTest, WorkInUserModeIsCountedAsBefore)
{
    SKIP_WITHOUT_HARDWARE_COUNTERS();
    SKIP_EXACT_COUNTS_UNDER_THREAD_SANITIZER();
    measure_spin("kernel.short_work", 1000, 300);
    measure_spin("kernel.long_work", 2000, 300);

    const double short_work = measured("kernel.short_work").event(HardwareEvent::instructions).minimum;
    const double long_work = measured("kernel.long_work").event(HardwareEvent::instructions).minimum;

    EXPECT_NEAR(long_work, 2 * short_work, short_work * 0.01);
}

TEST_F(KernelModeTest, KernelModeCannotChangeOnceAThreadMeasures)
{
    measure_spin("kernel.already_measuring", 1, 1);

    EXPECT_THROW(configure(Options{}), std::logic_error);
}
}  // namespace
}  // namespace cyclemeter::test
