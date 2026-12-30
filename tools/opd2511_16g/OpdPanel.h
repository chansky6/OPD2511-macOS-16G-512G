#pragma once
// Called every 500 ms. WindowServer and Dock must stay up for three seconds,
// with at least two new completed GPU presentations during that interval.
struct OpdPanelGate {
    unsigned samples = 0;
    uint64_t first = 0;
    bool ready(bool desktop, uint64_t done, bool failed) {
        if (!desktop || failed || !done || done < first) {
            samples = 0;
            first = 0;
            return false;
        }
        if (!samples) first = done;
        ++samples;
        return samples >= 7 && done - first >= 2;
    }
};

// Access only from the KTZ8869 work loop. Don't change the inherited brightness
// during registration, on empty/off requests, or after a failed I2C transaction.
struct OpdPanelControl {
    bool allow = false, active = false;
    bool initial(int32_t master, int32_t slave) {
        active = false;
        allow = master > 0 && master <= 2047 && master == slave;
        return allow;
    }
    uint32_t request(uint32_t goal) {
        if (!allow || !goal) return 0;
        active = true;
        return goal < 96u ? 96u : goal > 2047u ? 2047u : goal;
    }
    void fail() { allow = active = false; }
};
