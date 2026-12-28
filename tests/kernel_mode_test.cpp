// A process of its own: whether threads count the kernel is final after the first measurement, so this
// choice cannot share a test binary with tests that count user mode only.
#include "support.h"

#include <cyclemeter/cyclemeter.h>
#include <cyclemeter/report.h>

#include <gtest/gtest.h>

#include <stdexcept>

/// Skips the current test with an informative message when the running kernel or perf_event_paranoid does
/// not let this process count kernel-mode events.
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

/// Fixture that enables kernel-mode counting for the whole suite before any measurement locks this
/// environment flag for the process.
class KernelModeTest : public ::testing::Test
{
protected:
    /// Configures the process to count kernel mode as well, once before any test measures, since this
    /// choice cannot change after the first measurement.
    static void SetUpTestSuite()
    {
        Options options;
        options.count_kernel_mode = true;
        configure(options);
    }
};

// After a measurement, the environment flag kernel_mode_requested is true, confirming the suite's
// configuration choice was recorded.
TEST_F(KernelModeTest, ReportSaysThatKernelModeWasChosen)
{
    measure_spin("kernel.chosen", 10, 10);

    EXPECT_TRUE(collect_report().environment.kernel_mode_requested);
}

// Runs a block that makes system calls and expects the minimum instruction count to exceed a threshold
// achievable only when kernel-mode instructions are included.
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

// Measures short and long user-mode spin blocks and verifies the long block's minimum instructions is near
// twice the short one, so enabling kernel mode did not distort user counts.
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

// After a thread has measured, calling configure with default options (kernel mode off) throws because the
// kernel-mode choice is locked.
TEST_F(KernelModeTest, KernelModeCannotChangeOnceAThreadMeasures)
{
    measure_spin("kernel.already_measuring", 1, 1);

    EXPECT_THROW(configure(Options{}), std::logic_error);
}
}  // namespace
}  // namespace cyclemeter::test
