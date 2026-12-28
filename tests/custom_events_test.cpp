// A process of its own: the events of a process are final after its first measurement, so this choice
// cannot share a test binary with tests that measure the default events.
#include "support.h"

#include <cyclemeter/cyclemeter.h>
#include <cyclemeter/report.h>

#include <gtest/gtest.h>

#include <sstream>
#include <string>
#include <vector>

namespace cyclemeter::test
{
namespace
{
const std::vector<HardwareEvent> kChosenEvents = {HardwareEvent::instructions, HardwareEvent::cycles,
                                                  HardwareEvent::cache_misses};

/// Fixture that configures a specific hardware event set once for the whole suite before any measurement
/// locks the process events.
class CustomEventsTest : public ::testing::Test
{
protected:
    /// Installs the chosen three-event list via configure() once before any test measures, since event
    /// choice becomes final after the first measurement.
    static void SetUpTestSuite()
    {
        Options options;
        options.events = kChosenEvents;
        configure(options);
    }
};

// Measures a region then verifies the report's environment events and region event summaries appear in the
// same order as the chosen set.
TEST_F(CustomEventsTest, ReportListsTheChosenEventsInOrder)
{
    measure_spin("custom.order", 100, 10);

    const RegionReport region = measured("custom.order");

    EXPECT_EQ(collect_report().environment.events, kChosenEvents);
    ASSERT_EQ(region.events.size(), kChosenEvents.size());
    for (std::size_t position = 0; position < kChosenEvents.size(); ++position)
        EXPECT_EQ(region.events[position].event, kChosenEvents[position]);
}

// After a measurement, ensures an event absent from the chosen set (branches) has zero samples, confirming
// the event filter excludes unlisted counters.
TEST_F(CustomEventsTest, EventsThatWereNotChosenAreNotMeasured)
{
    measure_spin("custom.not_chosen", 100, 10);

    EXPECT_EQ(measured("custom.not_chosen").event(HardwareEvent::branches).samples, 0U);
}

// Stimulates the region with heavy work and checks that the cycles summary and its mean stay consistent
// even when cycles is not the first chosen event.
TEST_F(CustomEventsTest, CyclesKeepTheirPercentilesWhenTheyAreNotFirst)
{
    SKIP_WITHOUT_HARDWARE_COUNTERS();
    measure_spin("custom.cycles", 1000, 200);

    const RegionReport region = measured("custom.cycles");

    EXPECT_GT(region.cycles.median, 0.0);
    EXPECT_DOUBLE_EQ(region.event(HardwareEvent::cycles).mean, region.cycles.mean);
    EXPECT_GT(region.event(HardwareEvent::instructions).mean, 3'000.0);
}

// Renders the text report and asserts the name of a chosen event (cache misses) is present while an
// unchosen one (branch misses) is absent.
TEST_F(CustomEventsTest, TextReportHasALineForEachChosenEvent)
{
    measure_spin("custom.text", 100, 10);

    std::ostringstream out;
    write_text_report(out, collect_report());
    const std::string text = out.str();

    EXPECT_NE(text.find("cache misses"), std::string::npos) << text;
    EXPECT_EQ(text.find("branch misses"), std::string::npos) << text;
}

// Once measurement has occurred, reconfiguring with the identical event choice is accepted while a
// different choice (default events) is rejected.
TEST_F(CustomEventsTest, SameChoiceCanBeConfirmedLater)
{
    measure_spin("custom.confirm", 1, 1);

    Options same_choice;
    same_choice.events = kChosenEvents;

    EXPECT_NO_THROW(configure(same_choice));
    EXPECT_THROW(configure(Options{}), std::logic_error);
}
}  // namespace
}  // namespace cyclemeter::test
