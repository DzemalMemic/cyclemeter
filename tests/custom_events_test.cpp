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

class CustomEventsTest : public ::testing::Test
{
protected:
    static void SetUpTestSuite()
    {
        Options options;
        options.events = kChosenEvents;
        configure(options);
    }
};

TEST_F(CustomEventsTest, ReportListsTheChosenEventsInOrder)
{
    measure_spin("custom.order", 100, 10);

    const RegionReport region = measured("custom.order");

    EXPECT_EQ(collect_report().environment.events, kChosenEvents);
    ASSERT_EQ(region.events.size(), kChosenEvents.size());
    for (std::size_t position = 0; position < kChosenEvents.size(); ++position)
        EXPECT_EQ(region.events[position].event, kChosenEvents[position]);
}

TEST_F(CustomEventsTest, EventsThatWereNotChosenAreNotMeasured)
{
    measure_spin("custom.not_chosen", 100, 10);

    EXPECT_EQ(measured("custom.not_chosen").event(HardwareEvent::branches).samples, 0U);
}

TEST_F(CustomEventsTest, CyclesKeepTheirPercentilesWhenTheyAreNotFirst)
{
    SKIP_WITHOUT_HARDWARE_COUNTERS();
    measure_spin("custom.cycles", 1000, 200);

    const RegionReport region = measured("custom.cycles");

    EXPECT_GT(region.cycles.median, 0.0);
    EXPECT_DOUBLE_EQ(region.event(HardwareEvent::cycles).mean, region.cycles.mean);
    EXPECT_GT(region.event(HardwareEvent::instructions).mean, 3'000.0);
}

TEST_F(CustomEventsTest, TextReportHasALineForEachChosenEvent)
{
    measure_spin("custom.text", 100, 10);

    std::ostringstream out;
    write_text_report(out, collect_report());
    const std::string text = out.str();

    EXPECT_NE(text.find("cache misses"), std::string::npos) << text;
    EXPECT_EQ(text.find("branch misses"), std::string::npos) << text;
}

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
