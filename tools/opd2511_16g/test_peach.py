"""Selective offline checks for the 17cb:110e port. No firmware or hardware required."""
import struct
import unittest

import peach
from prepare import ROOT
from test_controls import run_cpp


def additions():
    patch = (ROOT/"patches/opd2511-16g/wcn7860.patch").read_text()
    return "\n".join(s[1:] for s in patch.splitlines() if s.startswith("+") and not s.startswith("+++"))


class PeachTests(unittest.TestCase):
    def test_actual_device_must_precede_the_terminator(self):
        def ids(*values):
            return b"".join(struct.pack("<II24x", 0x17cb if v else 0, v) for v in values)
        table = ids(0x1109, 0x1107, 0x110e, 0x1112, 0)
        peach.check_ids(table, 0)
        for wrong, pos in ((ids(0x1109, 0x1107, 0x1112, 0, 0x110e), 0),
                           (ids(0x1109, 0x1107, 0x1107, 0x1112, 0), 0),
                           (table[:64]+bytes(4)+table[68:], 0), (table[:-1], 0),
                           (table, -1), (table, 4)):
            with self.assertRaises(ValueError):
                peach.check_ids(wrong, pos)

    def test_chip_version_must_match_before_hw_init(self):
        src = additions()
        case = src[src.index("case WCN7860_DEVICE_ID:"):]
        case = case[:case.index("\n\t\tbreak;")+len("\n\t\tbreak;")]
        run_cpp(self, r"""
#include <cassert>
#include <cerrno>
enum { WCN7860_DEVICE_ID=0x110e, ATH12K_PCI_W7_SOC_HW_VERSION_2=2,
       ATH12K_HW_WCN7860_HW20=5, WINDOW_REG_ADDRESS_QCC2072=0x3278,
       ATH12K_BDF_SEARCH_BUS_AND_BOARD=1, ATH12K_QMI_MEMORY_MODE_DEFAULT=0 };
int ath12k_wifi7_msi_config[1], ath12k_wifi7_pci_ops_wcn7850;
struct Radio {
    struct { int bdf_search; } id;
    int *msi_config, *pci_ops;
    int window_reg_addr, hw_rev, target_mem_mode;
    bool static_window_map;
};
unsigned version;
void ath12k_wifi7_pci_read_hw_version(Radio *a, unsigned *major, unsigned *minor) {
    assert(!a->static_window_map && a->window_reg_addr==0x3278);
    *major=version; *minor=0;
}
#define dev_err(...) ((void)0)
int probe(unsigned id) {
    Radio r{}, *ab=&r, *ab_pci=ab;
    unsigned soc_hw_version_major,soc_hw_version_minor;
    switch(id) {
""" + case + r"""
    default: return -ENODEV;
    }
    return r.hw_rev;
}
int main() {
    for (version=0;version<16;++version)
        assert(probe(0x110e)==(version==2 ? 5 : -EOPNOTSUPP));
    assert(probe(0xffff)==-ENODEV);
}
""")

    def test_qdss_transfer_waits_for_both_replies_and_releases_memory(self):
        src = additions()
        end = src.index("\n};", src.index("struct qmi_wlanfw_qdss_download_resp_msg_v01"))
        msg = src[src.index("#define QMI_WLANFW_QDSS_DOWNLOAD_REQ_MSG"):end+3]
        start = src.index("static noinline_for_stack")
        fn = src[start:src.index("\n}", start)+2]
        run_cpp(self, r"""
#include <cassert>
#include <cerrno>
#include <cstddef>
#include <cstdint>
#include <cstring>
using u8=uint8_t;
using u32=uint32_t;
#define QMI_WLANFW_MAX_DATA_SIZE_V01 6144
struct qmi_response_type_v01 {int result, error;};
""" + msg + r"""
using Request=qmi_wlanfw_qdss_download_req_msg_v01;
using Reply=qmi_wlanfw_qdss_download_resp_msg_v01;
struct ath12k_base {struct {int handle;} qmi;};
struct firmware {const u8 *data; size_t size;};
struct qmi_txn {Reply *reply;};
u8 input[6245];
firmware sample{input,sizeof(input)};
int mode, calls, replies, cancels, releases, buffers;
#define noinline_for_stack
#define ATH12K_QDSS_FILE "qdss.cfg"
#define IS_ERR(x) (!(x))
#define PTR_ERR(x) (-ENOENT)
#define ath12k_err(...) ((void)0)
#define ath12k_warn(...) ((void)0)
#define msecs_to_jiffies(x) 1000
#define QMI_RESULT_SUCCESS_V01 0
#define GFP_KERNEL 0
#define qmi_wlanfw_qdss_download_resp_msg_v01_ei 0
#define qmi_wlanfw_qdss_download_req_msg_v01_ei 0
void ath12k_core_create_firmware_path(ath12k_base*,const char*,char*,size_t){}
firmware *ath12k_core_firmware_request(ath12k_base*,const char *p){
    assert(!strcmp(p,"qdss.cfg")); return mode==1 ? nullptr : &sample;
}
void release_firmware(const firmware *f){assert(f==&sample); ++releases;}
Request *kzalloc(size_t n,int){
    assert(n==sizeof(Request)); if(mode==2)return nullptr; ++buffers;return new Request{};
}
void kfree(Request *r){--buffers;delete r;}
int qmi_txn_init(int*,qmi_txn*t,int,Reply*r){t->reply=r; return mode==3 ? -1 : 0;}
int qmi_send_request(int*,void*,qmi_txn*,int type,int len,int,Request *p){
    assert(type==0x44 && len==6167 && calls<2 && calls==replies);
    assert(p->seg_id_valid && p->total_size_valid && p->data_valid && p->end_valid);
    assert(p->seg_id==(unsigned)calls && p->end==calls);
    assert(p->total_size==(calls ? 101u : 6245u));
    assert(p->data_len==(calls ? 101u : 6144u));
    assert(!memcmp(input+calls*6144,p->data,p->data_len));
    ++calls;
    return (mode==4 || (mode==5 && calls==2)) ? -EIO : 0;
}
void qmi_txn_cancel(qmi_txn*){++cancels;}
int qmi_txn_wait(qmi_txn*t,int){
    ++replies;
    if(mode==6)return -ETIMEDOUT;
    if(mode==7)t->reply->resp.result=1;
    return 0;
}
""" + fn + r"""
int main(){
    for (unsigned i=0;i<sizeof(input);i++) input[i]=i%251;
    ath12k_base ab{};
    for(mode=0;mode<=8;++mode){
        calls=replies=cancels=releases=0;
        sample.size=mode==8 ? 6244 : sizeof(input);
        int rc=ath12k_qmi_wlanfw_qdss_dnld_send(&ab);
        assert((mode==0)==(rc==0));
        assert(releases==(mode==1 ? 0:1) && buffers==0);
        assert(cancels==(mode==4 || mode==5));
        if(mode==0)assert(calls==2 && replies==2);
        if(mode==6 || mode==7)assert(calls==1);
        if(mode==8)assert(!calls);
    }
}
""")
