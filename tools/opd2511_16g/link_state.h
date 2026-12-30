// TX_FSM_HIBERN8 is value 1 of MPHY_TX_FSM_STATE, lane zero. Interrupt status
// alone records prior events, not the present link state (ufs-qcom.c).
enum { LINK_STOP, LINK_EXIT_HIBERN8, LINK_QUERY_READY };
static int link_action(uint32_t hcs, uint32_t status, uint32_t doorbell, uint32_t tx)
{
    // Controller ready, no fatal/UIC errors, no outstanding transfers.
    if ((hcs & 0x0b) != 0x0b || (status & 0x70804) || doorbell || tx > 0xf)
        return LINK_STOP;
    return tx == 1 ? LINK_EXIT_HIBERN8 : LINK_QUERY_READY;
}
