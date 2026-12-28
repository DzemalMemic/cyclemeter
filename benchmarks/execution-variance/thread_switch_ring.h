#pragma once

#include <cerrno>
#include <cstdint>
#include <cstring>
#include <linux/perf_event.h>
#include <stdexcept>
#include <system_error>
#include <sys/ioctl.h>
#include <sys/mman.h>
#include <sys/syscall.h>
#include <unistd.h>

namespace cyclemeter_benchmark
{
// A single per-thread event without sample_id_all emits header-only OUT/IN pairs.
// The writable mapping never consumes or overwrites records during this short run.
inline void verify_switches(const void* data, std::uint64_t capacity, std::uint64_t head,
                            std::uint64_t switches)
{
    constexpr auto record = sizeof(perf_event_header);
    if (head >= capacity || head % (2 * record) || head / (2 * record) != switches)
        throw std::runtime_error("incomplete switch ring");
    for (std::uint64_t position = 0; position < head; position += record)
    {
        perf_event_header header{};
        std::memcpy(&header, static_cast<const unsigned char*>(data) + position, record);
        const bool out = (header.misc & PERF_RECORD_MISC_SWITCH_OUT) != 0;
        if (header.type != PERF_RECORD_SWITCH || header.size != record ||
            out != (position % (2 * record) == 0))
            throw std::runtime_error("unexpected switch record");
    }
}

// Single measuring thread. Bracket with position(), then finish before publishing any results.
class ThreadSwitchRing
{
public:
    /// Opens the software context-switch perf event, maps 17 pages shared, checks the initial layout is
    /// empty and sane, and enables counting or throws after cleaning up.
    ThreadSwitchRing()
    {
        const long page = ::sysconf(_SC_PAGESIZE);
        if (page <= 0)
            throw std::runtime_error("cannot determine perf page size");
        length_ = 17 * static_cast<std::size_t>(page);
        perf_event_attr event{};
        event.size = sizeof(event);
        event.type = PERF_TYPE_SOFTWARE;
        event.config = PERF_COUNT_SW_CONTEXT_SWITCHES;
        event.disabled = 1;
        event.context_switch = 1;
        event.read_format = PERF_FORMAT_TOTAL_TIME_ENABLED | PERF_FORMAT_TOTAL_TIME_RUNNING;
        fd_ = static_cast<int>(::syscall(SYS_perf_event_open, &event, 0, -1, -1, PERF_FLAG_FD_CLOEXEC));
        if (fd_ < 0)
            throw std::system_error(errno, std::generic_category(), "open thread switch ring");
        void* mapping = ::mmap(nullptr, length_, PROT_READ | PROT_WRITE, MAP_SHARED, fd_, 0);
        if (mapping == MAP_FAILED)
        {
            const int error = errno;
            ::close(fd_);
            throw std::system_error(error, std::generic_category(), "map thread switch ring");
        }
        page_ = static_cast<perf_event_mmap_page*>(mapping);
        if (page_->data_offset != static_cast<std::uint64_t>(page) || page_->data_size != length_ - page ||
            page_->data_tail || position())
        {
            release();
            throw std::runtime_error("invalid switch ring layout");
        }
        if (::ioctl(fd_, PERF_EVENT_IOC_ENABLE, 0) < 0)
        {
            const int error = errno;
            release();
            throw std::system_error(error, std::generic_category(), "enable thread switch ring");
        }
    }

    /// Forbids copy construction because the owned perf file descriptor and shared mmap mapping cannot be
    /// duplicated without producing two owners of the same kernel resources.
    ThreadSwitchRing(const ThreadSwitchRing&) = delete;
    /// Forbids copy assignment for the same reason, since the owned perf file descriptor and shared mapping
    /// must remain under a single owner for correct release.
    ThreadSwitchRing& operator=(const ThreadSwitchRing&) = delete;
    /// Releases the shared mapping and the perf file descriptor when the ring goes out of scope so no
    /// kernel resources leak past the measurement run.
    ~ThreadSwitchRing() { release(); }

    /// Returns the current producer head of the ring with an acquire load and a compiler fence so
    /// neighboring workload reads are not reordered across the boundary.
    std::uint64_t position() const
    {
        // Keep the preceding workload before this boundary and the next workload after it.
        __atomic_signal_fence(__ATOMIC_SEQ_CST);
        return __atomic_load_n(&page_->data_head, __ATOMIC_ACQUIRE);
    }

    /// Disable the event, check time coverage and compare the reported switch count with the recorded OUT
    /// and IN pairs to detect inconsistent evidence.
    std::uint64_t finish() const
    {
        if (::ioctl(fd_, PERF_EVENT_IOC_DISABLE, 0) < 0)
            throw std::system_error(errno, std::generic_category(), "disable thread switch ring");
        struct
        {
            std::uint64_t switches, enabled, running;
        } sample{};
        ssize_t bytes;
        do
        {
            bytes = ::read(fd_, &sample, sizeof(sample));
        } while (bytes < 0 && errno == EINTR);
        if (bytes < 0)
            throw std::system_error(errno, std::generic_category(), "read thread switch total");
        if (bytes != sizeof(sample) || !sample.enabled || sample.enabled != sample.running)
            throw std::runtime_error("incomplete thread switch coverage");
        verify_switches(reinterpret_cast<const unsigned char*>(page_) + page_->data_offset, page_->data_size,
                        position(), sample.switches);
        return sample.switches;
    }

private:
    /// Shared teardown helper that unmaps the ring and closes the perf file descriptor, called by both the
    /// destructor and the constructor's error path.
    void release()
    {
        ::munmap(page_, length_);
        ::close(fd_);
    }

    int fd_;
    std::size_t length_;
    perf_event_mmap_page* page_;
};
}  // namespace cyclemeter_benchmark
