#pragma once

#include "platform.h"

#if CYCLEMETER_HAS_PERF_EVENTS
#include "perf_events/counter_group.h"
#else
#include "portable/counter_group.h"
#endif
