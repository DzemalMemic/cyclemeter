#pragma once

// Select the Linux perf or portable implementation here so both expose the same interface to the
// capture code.
#include "platform.h"

#if CYCLEMETER_HAS_PERF_EVENTS
#include "perf_events/counter_group.h"
#else
#include "portable/counter_group.h"
#endif
