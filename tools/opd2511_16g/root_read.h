// Only the SHNGROOT extent. No access to the overlay or either neighboring extent.
static bool root_read_ok(bool verified, uint8_t lun, const uint8_t *c, size_t n,
                         uint32_t dir, uint32_t dma, uint32_t bytes)
{
    if (!verified || lun || !c || n != 10 || c[0] != 0x28 || c[1] || c[6] || c[7] ||
        c[9] || !c[8] || c[8] > 28 || dir != 2 || dma != 8192 || bytes != c[8]*4096U)
        return false;
    uint32_t first = ((uint32_t)c[2]<<24) | ((uint32_t)c[3]<<16) | ((uint32_t)c[4]<<8) | c[5];
    return first >= 99278592U && first < 103542784U && c[8] <= 103542784U-first;
}
