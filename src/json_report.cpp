#include <cyclemeter/report.h>

#include <cmath>
#include <cstdio>
#include <iomanip>
#include <limits>
#include <locale>
#include <ostream>
#include <sstream>
#include <string>

namespace cyclemeter
{
namespace
{
std::string json_string(std::string_view text)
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
    if (!std::isfinite(value))
        return "null";
    std::ostringstream digits;
    digits.imbue(std::locale::classic());
    digits << std::setprecision(std::numeric_limits<double>::max_digits10) << value;
    return digits.str();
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
           ", \"mad\": " + (summary.percentiles_exact ? number(summary.mad) : "null") +
           ", \"outliers\": " + (summary.percentiles_exact ? std::to_string(summary.outliers) : "null") +
           ", \"median_ci95\": " +
           (summary.samples >= 6 ? "[" + number(summary.median_low) + ", " + number(summary.median_high) + "]"
                                 : "null") +
           ", \"percentiles_exact\": " + (summary.percentiles_exact ? "true" : "false") + "}";
}

std::string to_json(const std::vector<HardwareEvent>& events)
{
    std::string json = "[";
    for (const HardwareEvent event : events)
        json += (json.size() > 1 ? ", " : "") + json_string(name_of(event));
    return json + "]";
}

std::string to_json(const std::vector<EventSummary>& events)
{
    std::string json = "{";
    for (const EventSummary& summary : events)
        json += (json.size() > 1 ? ", " : "") + json_string(name_of(summary.event)) + ": " +
                to_json(summary.range);
    return json + "}";
}

void write_event_counts(std::ostream& out, const std::vector<WorkerEventReport>& events)
{
    out << '{';
    const char* separator = "";
    for (const WorkerEventReport& event : events)
    {
        out << separator << json_string(name_of(event.event)) << ": {\"samples\": " << event.samples
            << ", \"available\": " << (event.available ? "true" : "false") << '}';
        separator = ", ";
    }
    out << '}';
}

void write_worker_regions(std::ostream& out, const std::vector<WorkerRegionReport>& regions)
{
    out << '[';
    const char* separator = "";
    for (const WorkerRegionReport& region : regions)
    {
        out << separator << "{\"name\": " << json_string(region.name)
            << ", \"counter_eligible_samples\": " << region.counter_eligible_samples << ", \"events\": ";
        write_event_counts(out, region.events);
        out << ", \"kernel_events\": ";
        write_event_counts(out, region.kernel_events);
        out << '}';
        separator = ", ";
    }
    out << ']';
}

void write_worker_counters(std::ostream& out, const std::vector<WorkerCounterReport>& workers)
{
    out << '[';
    const char* separator = "";
    for (const WorkerCounterReport& worker : workers)
    {
        out << separator << "{\"worker_id\": " << worker.worker_id
            << ", \"counter_access\": " << json_string(name_of(worker.counter_access))
            << ", \"kernel_mode_counted\": " << (worker.kernel_mode_counted ? "true" : "false")
            << ", \"latency_samples\": " << worker.latency_samples << ", \"events\": ";
        write_event_counts(out, worker.events);
        out << ", \"kernel_events\": ";
        write_event_counts(out, worker.kernel_events);
        out << ", \"regions\": ";
        write_worker_regions(out, worker.regions);
        out << '}';
        separator = ", ";
    }
    out << ']';
}

void write_environment(std::ostream& out, const Environment& environment)
{
    out << "  \"environment\": {\n"
        << "    \"counter_access\": " << json_string(name_of(environment.counter_access)) << ",\n"
        << "    \"kernel_mode_requested\": " << (environment.kernel_mode_requested ? "true" : "false")
        << ",\n"
        << "    \"kernel_mode_counted\": " << (environment.kernel_mode_counted ? "true" : "false") << ",\n"
        << "    \"measure_one_in\": " << environment.measure_one_in << ",\n"
        << "    \"events\": " << to_json(environment.events) << ",\n"
        << "    \"kernel_events\": " << to_json(environment.kernel_events) << ",\n"
        << "    \"measured_threads\": " << environment.measured_threads << ",\n"
        << "    \"threads_without_counters\": " << environment.threads_without_counters << ",\n"
        << "    \"timestamp_source\": " << json_string(environment.timestamp_source) << ",\n"
        << "    \"nanoseconds_per_tick\": " << number(environment.nanoseconds_per_tick) << ",\n"
        << "    \"invariant_timestamps\": " << (environment.invariant_timestamps ? "true" : "false") << ",\n"
        << "    \"interrupted_samples_discarded\": "
        << (environment.interrupted_samples_discarded ? "true" : "false") << ",\n"
        << "    \"compensated_cost\": {\"latency_ns\": " << number(environment.compensated_cost.latency_ns)
        << ", \"cycles\": " << environment.compensated_cost.cycles
        << ", \"instructions\": " << environment.compensated_cost.instructions
        << ", \"kernel_cycles\": " << environment.compensated_cost.kernel_cycles
        << ", \"kernel_instructions\": " << environment.compensated_cost.kernel_instructions << "},\n"
        << "    \"exact_samples_per_region\": " << environment.exact_samples_per_region << ",\n"
        << "    \"worker_counters\": ";
    write_worker_counters(out, environment.worker_counters);
    out << "\n  }";
}

void write_region(std::ostream& out, const RegionReport& region)
{
    out << "    {\n";
    if (region.benchmark)
    {
        const auto& b = *region.benchmark;
        out << "      \"benchmark\": {\"warmup_windows\": " << b.warmup_windows
            << ", \"warmup_stable\": " << (b.warmup_stable ? "true" : "false")
            << ", \"empty_cycles_before\": "
            << (b.minimum_reliable_cycles != 0.0 ? number(b.before_cycles) : "null")
            << ", \"empty_cycles_after\": "
            << (b.minimum_reliable_cycles != 0.0 ? number(b.after_cycles) : "null")
            << ", \"minimum_reliable_cycles\": "
            << (b.minimum_reliable_cycles != 0.0 ? number(b.minimum_reliable_cycles) : "null") << "},\n";
    }
    out << "      \"name\": " << json_string(region.name) << ",\n"
        << "      \"operations_per_sample\": " << region.operations_per_sample << ",\n"
        << "      \"quality\": " << json_string(region.quality()) << ",\n"
        << "      \"cpu_observations\": " << region.cpu_observations << ",\n"
        << "      \"cpu_migrations\": " << region.cpu_migrations << ",\n"
        << "      \"discarded_samples\": " << region.discarded_samples << ",\n"
        << "      \"interrupted_samples\": " << region.interrupted_samples << ",\n"
        << "      \"skipped_executions\": " << region.skipped_executions << ",\n"
        << "      \"latency_ns\": " << to_json(region.latency_ns) << ",\n"
        << "      \"all_latency_ns\": " << to_json(region.all_latency_ns) << ",\n"
        << "      \"cycles\": " << to_json(region.cycles) << ",\n"
        << "      \"kernel_cycles\": " << to_json(region.kernel_cycles) << ",\n"
        << "      \"counter_schedule_changes\": " << region.counter_schedule_changes << ",\n"
        << "      \"instrument_disturbances\": " << region.instrument_disturbances << ",\n"
        << "      \"counter_read_failures\": " << region.counter_read_failures << ",\n"
        << "      \"counter_coverage_gaps\": " << region.counter_coverage_gaps << ",\n"
        << "      \"invalid_timestamps\": " << region.invalid_timestamps << ",\n"
        << "      \"counter_eligible_samples\": " << region.counter_eligible_samples << ",\n"
        << "      \"events\": " << to_json(region.events) << ",\n"
        << "      \"kernel_events\": " << to_json(region.kernel_events) << "\n"
        << "    }";
}
}  // namespace

void write_json_report(std::ostream& destination, const Report& report)
{
    if (!destination)
        return;
    std::ostream out(destination.rdbuf());
    out.imbue(std::locale::classic());
    out << "{\n  \"schema_version\": 2,\n";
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
    if (!out)
        destination.setstate(out.rdstate());
}
}  // namespace cyclemeter
