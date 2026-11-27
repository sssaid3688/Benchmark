#include <cstdint>
#include <iostream>
#include "collective/sm100_fmha_fwd_mainloop_mxfp8_n128_pvmx.hpp"

using namespace cute;
using StrideQ = tuple<int64_t, _1, tuple<tuple<int64_t, int64_t>, int64_t>>;
using StrideK = tuple<int64_t, _1, tuple<tuple<_0, int64_t>, int64_t>>;
using Mainloop = cutlass::fmha::collective::Sm100FmhaFwdMainloopTmaWarpspecializedMxfp8<
    cutlass::float_e4m3_t, float, float, Shape<_128, _128, _128>,
    StrideQ, StrideK, StrideK, cutlass::fmha::collective::ResidualMask>;

int main() {
  // Type constants only: this executable does not initialize or launch CUDA.
  std::cout << "{\n"
            << "  \"q_data_bytes\": " << Mainloop::TransactionBytesLoadQ_data << ",\n"
            << "  \"q_scale_bytes\": " << Mainloop::TransactionBytesLoadSFQ << ",\n"
            << "  \"k_data_bytes\": " << Mainloop::TransactionBytesLoadK_data << ",\n"
            << "  \"v_data_bytes\": " << Mainloop::TransactionBytesLoadV_data << ",\n"
            << "  \"k_scale_bytes\": " << Mainloop::TransactionBytesLoadSFK << ",\n"
            << "  \"v_scale_layout_bytes\": "
            << cutlass::bits_to_bytes(cosize(take<0,3>(Mainloop::SmemLayoutSFV{})) *
                                      cute::sizeof_bits_v<Mainloop::ElementSF>) << ",\n"
            << "  \"k_transaction_bytes\": " << Mainloop::TransactionBytesLoadK << ",\n"
            << "  \"v_transaction_bytes\": " << Mainloop::TransactionBytesLoadV << ",\n"
            << "  \"q_stages\": " << Mainloop::StageCountQ << ",\n"
            << "  \"kv_stages\": " << Mainloop::StageCountKV << ",\n"
            << "  \"tensor_storage_bytes\": " << sizeof(Mainloop::TensorStorage) << "\n}\n";
}
