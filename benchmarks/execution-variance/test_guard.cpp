#include "guard.h"
#include <cassert>

/// Check that either type of switch invalidates its own interval and that later boundaries and independent
/// guards start from their own readings.
int main()
{
    // Voluntary-only change is rejected.
    SwitchGuard voluntary({0, 0});
    assert(!voluntary.close({1, 0}));

    // Involuntary-only change is rejected.
    SwitchGuard involuntary({0, 0});
    assert(!involuntary.close({0, 1}));

    // Both counts changing is rejected.
    SwitchGuard both({0, 0});
    assert(!both.close({2, 3}));

    // Nonzero initial: equal end is accepted twice in a row.
    SwitchGuard nonzero({5, 7});
    assert(nonzero.close({5, 7}));
    assert(nonzero.close({5, 7}));

    // Repeated changes: every close advances the snapshot,
    // so a final equal pair must be accepted.
    SwitchGuard repeated({0, 0});
    assert(!repeated.close({1, 0}));
    assert(!repeated.close({1, 1}));
    assert(repeated.close({1, 1}));

    // Clean interval directly after a rejected one succeeds
    // only if the rejected end became the new snapshot.
    SwitchGuard clean({10, 20});
    assert(!clean.close({11, 20}));
    assert(clean.close({11, 20}));

    // Independent instances keep private snapshots.
    SwitchGuard a({0, 0});
    SwitchGuard b({100, 200});
    assert(!a.close({1, 0}));
    assert(b.close({100, 200}));
    assert(a.close({1, 0}));
    return 0;
}
