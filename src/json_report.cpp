#include <cyclemeter/report.h>

#include <cstdio>
#include <ostream>
#include <string>

namespace cyclemeter
{
namespace
{
std::string quoted(std::string_view text)
{
    std::string json = "\"";
    for (const char character : text)
    {
        switch (character)
        {
            case '"':
                json += "\\\"";
                break;
            case '\\':
                json += "\\\\";
                break;
            case '\n':
                json += "\\n";
                break;
            case '\t':
                json += "\\t";
                break;
            default:
                if (static_cast<unsigned char>(character) < 0x20)
                {
                    char escaped[8];
                    std::snprintf(escaped, sizeof(escaped), "\\u%04x", static_cast<unsigned>(character));
                    json += escaped;
                }
                else
                {
                    json += character;
                }
        }
    }
    return json + '"';
}

std::string number(double value)
{
    char digits[64];
    std::snprintf(digits, sizeof(digits), "%.12g", value);
    return digits;
}

const char* name_of(CounterAccess access)
{
    switch (access)
    {
        case CounterAccess::user_space:
            return "user_space";
        case CounterAccess::system_call:
            return "system_call";
        case CounterAccess::unavailable:
            break;
    }
    return "unavailable";
}

std::string to_json(const RangeSummary& summary)
{
    return "{\"samples\": " + std::to_string(summary.samples) + ", \"minimum\": " + number(summary.minimum) +
           ", \"mean\": " + number(summary.mean) + ", \"maximum\": " + number(summary.maximum) + "}";
}

std::string to_json(const DistributionSummary& summary)
{
    return "{\"samples\": " + std::to_string(summary.samples) + ", \"minimum\": " + number(summary.minimum) +
           ", \"mean\": " + number(summary.mean) + ", \"median\": " + number(summary.median) +
           ", \"p90\": " + number(summary.p90) + ", \"p99\": " + number(summary.p99) +
           ", \"maximum\": " + number(summary.maximum) +
           ", \"percentiles_exact\": " + (summary.percentiles_exact ? "true" : "false") + "}";
}

std::string to_json(const std::vector<HardwareEvent>& events)
{
    std::string json = "[";
    for (const HardwareEvent event : events)
        json += (json.size() > 1 ? ", " : "") + quoted(name_of(event));
    return json + "]";
}

std::string to_json(const std::vector<EventSummary>& events)
{
    std::string json = "{";
    for (const EventSummary& summary : events)
        json +=
            (json.size() > 1 ? ", " : "") + quoted(name_of(summary.event)) + ": " + to_json(summary.range);
    return json + "}";
}

void write_worker_counters(std::ostream& out, const std::vector<WorkerCounterReport>& workers)
{
    out << '[';
    const char* separator = "";
    for (const WorkerCounterReport& worker : workers)
    {
        out << separator << "{\"worker_id\": " << worker.worker_id
            << ", \"counter_access\": " << quoted(name_of(worker.counter_access))
            << ", \"kernel_mode_counted\": " << (worker.kernel_mode_counted ? "true" : "false")
            << ", \"latency_samples\": " << worker.latency_samples << ", \"events\": {";
        const char* event_separator = "";
        for (const WorkerEventReport& event : worker.events)
        {
            out << event_separator << quoted(name_of(event.event)) << ": {\"samples\": " << event.samples
                << ", \"available\": " << (event.available ? "true" : "false") << '}';
            event_separator = ", ";
        }
        out << "}}";
        separator = ", ";
    }
    out << ']';
}

void write_environment(std::ostream& out, const Environment& environment)
{
    out << "  \"environment\": {\n"
        << "    \"counter_access\": " << quoted(name_of(environment.counter_access)) << ",\n"
        << "    \"kernel_mode_requested\": " << (environment.kernel_mode_requested ? "true" : "false")
        << ",\n"
        << "    \"kernel_mode_counted\": " << (environment.kernel_mode_counted ? "true" : "false") << ",\n"
        << "    \"measure_one_in\": " << environment.measure_one_in << ",\n"
        << "    \"events\": " << to_json(environment.events) << ",\n"
        << "    \"measured_threads\": " << environment.measured_threads << ",\n"
        << "    \"threads_without_counters\": " << environment.threads_without_counters << ",\n"
        << "    \"timestamp_source\": " << quoted(environment.timestamp_source) << ",\n"
        << "    \"nanoseconds_per_tick\": " << number(environment.nanoseconds_per_tick) << ",\n"
        << "    \"invariant_timestamps\": " << (environment.invariant_timestamps ? "true" : "false") << ",\n"
        << "    \"interrupted_samples_discarded\": "
        << (environment.interrupted_samples_discarded ? "true" : "false") << ",\n"
        << "    \"compensated_cost\": {\"latency_ns\": " << number(environment.compensated_cost.latency_ns)
        << ", \"cycles\": " << environment.compensated_cost.cycles
        << ", \"instructions\": " << environment.compensated_cost.instructions << "},\n"
        << "    \"exact_samples_per_region\": " << environment.exact_samples_per_region << ",\n"
        << "    \"worker_counters\": ";
    write_worker_counters(out, environment.worker_counters);
    out << "\n  }";
}

void write_region(std::ostream& out, const RegionReport& region)
{
    out << "    {\n"
        << "      \"name\": " << quoted(region.name) << ",\n"
        << "      \"interrupted_samples\": " << region.interrupted_samples << ",\n"
        << "      \"skipped_executions\": " << region.skipped_executions << ",\n"
        << "      \"latency_ns\": " << to_json(region.latency_ns) << ",\n"
        << "      \"all_latency_ns\": " << to_json(region.all_latency_ns) << ",\n"
        << "      \"cycles\": " << to_json(region.cycles) << ",\n"
        << "      \"counter_schedule_changes\": " << region.counter_schedule_changes << ",\n"
        << "      \"instrument_disturbances\": " << region.instrument_disturbances << ",\n"
        << "      \"counter_read_failures\": " << region.counter_read_failures << ",\n"
        << "      \"counter_coverage_gaps\": " << region.counter_coverage_gaps << ",\n"
        << "      \"invalid_timestamps\": " << region.invalid_timestamps << ",\n"
        << "      \"events\": " << to_json(region.events) << "\n"
        << "    }";
}
}  // namespace

void write_json_report(std::ostream& out, const Report& report)
{
    out << "{\n";
    write_environment(out, report.environment);
    out << ",\n  \"regions\": [";
    const char* separator = "\n";
    for (const RegionReport& region : report.regions)
    {
        out << separator;
        write_region(out, region);
        separator = ",\n";
    }
    out << (report.regions.empty() ? "]" : "\n  ]") << "\n}\n";
}
}  // namespace cyclemeter
