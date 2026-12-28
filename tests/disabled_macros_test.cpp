// Built with CYCLEMETER_DISABLED: the macros must still compile, and must do nothing.
#include <cyclemeter/cyclemeter.h>
#include <cyclemeter/report.h>

#include <gtest/gtest.h>

namespace
{
// When built with CYCLEMETER_DISABLED, the begin/end/scope macros must compile and record nothing, so the
// report has no regions.
TEST(DisabledMacrosTest, MacrosLeaveNoTrace)
{
    CYCLEMETER_BEGIN(disabled_block);
    CYCLEMETER_END(disabled_block);
    {
        CYCLEMETER_SCOPE(disabled_scope);
    }

    EXPECT_TRUE(cyclemeter::collect_report().regions.empty());
}
}  // namespace
