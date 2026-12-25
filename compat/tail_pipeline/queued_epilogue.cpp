#include <torch/extension.h>
#include "torch_npu/csrc/framework/OpCommand.h"
#include "torch_npu/csrc/core/npu/NPUCachingAllocator.h"
#include "torch_npu/csrc/core/npu/NPUFunctions.h"
#include "torch_npu/csrc/core/npu/NPUStream.h"
#include <cmath>

extern "C" int rtKernelLaunch(const void*, uint32_t, void*, uint32_t, void*, void*);

void enqueue(at::Tensor source, at::Tensor output, at::Tensor flags, int64_t stub, double factor) {
    TORCH_CHECK(source.device().type() == c10::DeviceType::PrivateUse1 &&
                output.device() == source.device() && flags.device() == source.device() &&
                c10_npu::current_device() == source.device().index(), "Matching current NPU required");
    TORCH_CHECK(source.scalar_type() == at::kHalf && output.scalar_type() == at::kFloat &&
                flags.scalar_type() == at::kShort, "FP16 input, rounded FP32 transport output, int16 flags required");
    TORCH_CHECK(!at::GradMode::is_enabled(), "Inference only");
    auto count = source.numel();
    TORCH_CHECK(count > 0 && count <= (1LL << 30) && count % 16 == 0 && output.numel() == count &&
                flags.numel() == 32 * 3 * 16, "Invalid sizes");
    for (const auto& tensor : {source, output, flags}) {
        TORCH_CHECK(tensor.is_contiguous() && !tensor.requires_grad() &&
                    reinterpret_cast<uintptr_t>(tensor.data_ptr()) % 32 == 0,
                    "Contiguous aligned inference tensors required");
    }
    TORCH_CHECK(source.storage().data_ptr().get() != output.storage().data_ptr().get() &&
                source.storage().data_ptr().get() != flags.storage().data_ptr().get() &&
                output.storage().data_ptr().get() != flags.storage().data_ptr().get(), "Distinct storages required");
    TORCH_CHECK(stub != 0 && std::isfinite(factor) && std::isfinite(static_cast<float>(factor)), "Invalid factor or stub");
    auto stream = c10_npu::getCurrentNPUStream(source.device().index());
    auto raw_stream = stream.stream(false);
    for (const auto& tensor : {source, output, flags})
        c10_npu::NPUCachingAllocator::recordStream(tensor.storage().data_ptr(), stream);
    auto launch = [source, output, flags, stub, factor, count, raw_stream]() -> int {
        struct Arguments { void* source; void* output; void* flags; int64_t count; float factor; uint32_t padding; };
        Arguments args = {source.data_ptr(), output.data_ptr(), flags.data_ptr(), count, static_cast<float>(factor), 0};
        return rtKernelLaunch(reinterpret_cast<const void*>(stub), 32, &args, sizeof(args), nullptr, raw_stream);
    };
    at_npu::native::OpCommand::RunOpApi("ExperimentRoundedTransportEpilogue", launch);
}

PYBIND11_MODULE(TORCH_EXTENSION_NAME, module) {
    module.def("enqueue", &enqueue, pybind11::call_guard<pybind11::gil_scoped_release>());
}
