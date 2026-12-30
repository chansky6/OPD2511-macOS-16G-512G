// Included inside NativeHidInput. All state transitions run on inputLoop.
// Prepare the neutral report before sending modifiers. Never sleep on the touch loop.
IOTimerEventSource *opdTimer = nullptr;
IOBufferMemoryDescriptor *opdMods = nullptr, *opdQ = nullptr, *opdUp = nullptr;
unsigned opdPhase = 0;

void opdCancel() {
    if (opdTimer) opdTimer->cancelTimeout();
    if (opdPhase && opdUp && submitReport(opdUp) != kIOReturnSuccess)
        (void)submitReport(opdUp);
    opdPhase = 0;
    OSSafeReleaseNULL(opdUp);
    OSSafeReleaseNULL(opdQ);
    OSSafeReleaseNULL(opdMods);
}

void opdBegin() {
    if (!opdTimer || opdPhase || (buttons & 2u)) return;
    const unsigned char mods[9] = {1, 0x09}, chord[9] = {1, 0x09, 0, 0x14}, up[9] = {1};
    opdMods = IOBufferMemoryDescriptor::withBytes(mods, sizeof(mods), kIODirectionNone);
    opdQ = IOBufferMemoryDescriptor::withBytes(chord, sizeof(chord), kIODirectionNone);
    opdUp = IOBufferMemoryDescriptor::withBytes(up, sizeof(up), kIODirectionNone);
    if (!opdMods || !opdQ || !opdUp) { opdCancel(); return; }
    opdPhase = 1;
    if (submitReport(opdMods) != kIOReturnSuccess || opdTimer->setTimeoutMS(35) != kIOReturnSuccess)
        opdCancel();
}

static void opdTick(OSObject *owner, IOTimerEventSource *timer) {
    auto *self = OSDynamicCast(NativeHidInput, owner);
    if (!self || self->opdTimer != timer || !self->opdPhase) return;
    if (self->opdPhase >= 3) { self->opdCancel(); return; }
    const bool press = self->opdPhase++ == 1;
    if (self->submitReport(press ? self->opdQ : self->opdMods) != kIOReturnSuccess ||
        timer->setTimeoutMS(press ? 70 : 35) != kIOReturnSuccess)
        self->opdCancel();
}
