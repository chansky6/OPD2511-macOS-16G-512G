// Only the one-shot pre-VFS storage diagnostic uses this command filter.
static bool gpt_command(uint8_t lun, const uint8_t *c, size_t n, uint32_t dir,
                        uint32_t dma, uint32_t bytes)
{
    if (lun || !c) return false;
    if (!dir && n == 6 && !bytes && !dma)
        return !(c[0] | c[1] | c[2] | c[3] | c[4] | c[5]); // TEST UNIT READY
    if (dir != 2 || n != 10 || dma != 8192 || bytes != 4096 ||
        c[0] != 0x28 || c[1] || c[6] || c[7] || c[8] != 1 || c[9]) return false;
    uint32_t block = ((uint32_t)c[2]<<24) | ((uint32_t)c[3]<<16) | ((uint32_t)c[4]<<8) | c[5];
    return block <= 5 || (block >= 124444667 && block <= 124444671);
}
