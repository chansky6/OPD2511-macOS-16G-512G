// Heartbeat ticks once a second. A stationary desktop is not a stalled swap.
struct OpdGpuProgress {
    uint64_t previous;
    unsigned waiting, busy;
    bool stalled(unsigned now, bool pending, uint64_t offered, uint64_t done, bool failed) {
        if (failed) return true;
        if (done != previous) {
            previous = done;
            busy = waiting = 0;
        }
        waiting = pending ? waiting + 1 : 0;
        busy = offered > done ? busy + 1 : 0;
        return busy >= 30 || waiting >= 90 || (!done && now >= 420);
    }
};
