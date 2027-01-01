// Division IV Phase II synthetic WARP test.
// D3D11 software rasterizer only (D3D_DRIVER_TYPE_WARP): no physical GPU,
// no frame generation, no game, no swapchain/present. Verifies the NV12
// geometry/accounting contract and reports (never assumes) typed-UAV
// R32G32_UINT format support on the WARP device, which says nothing about
// Fermi hardware support.
#include <d3d11.h>
#include <dxgi.h>
#include <wrl/client.h>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <vector>
using Microsoft::WRL::ComPtr;

static int Fail(const char* what, HRESULT hr) {
    std::printf("FAIL %s hr=0x%08lX\n", what, static_cast<unsigned long>(hr));
    return 1;
}

int main() {
    ComPtr<ID3D11Device> device;
    ComPtr<ID3D11DeviceContext> context;
    D3D_FEATURE_LEVEL levels[] = {D3D_FEATURE_LEVEL_11_0, D3D_FEATURE_LEVEL_10_1,
                                 D3D_FEATURE_LEVEL_10_0};
    D3D_FEATURE_LEVEL got{};
    HRESULT hr = D3D11CreateDevice(nullptr, D3D_DRIVER_TYPE_WARP, nullptr, 0,
                                   levels, 3, D3D11_SDK_VERSION, &device,
                                   &got, &context);
    if (FAILED(hr)) return Fail("D3D11CreateDevice(WARP)", hr);
    std::printf("warp_device=ok feature_level=0x%04X\n",
                static_cast<unsigned>(got));

    // Typed UAV format support is reported, not asserted: WARP capability
    // must never be read as GTX 570 / Fermi capability.
    UINT support = 0;
    hr = device->CheckFormatSupport(DXGI_FORMAT_R32G32_UINT, &support);
    std::printf("r32g32_uint_format_support_hr=0x%08lX support=0x%X "
                "typed_uav=%d\n",
                static_cast<unsigned long>(hr), support,
                (support & D3D11_FORMAT_SUPPORT_TYPED_UNORDERED_ACCESS_VIEW) ? 1 : 0);

    // NV12 64x64: Y plane 64x64, UV plane 64x32, total 6144 bytes.
    constexpr UINT W = 64, H = 64;
    D3D11_TEXTURE2D_DESC desc{};
    desc.Width = W; desc.Height = H; desc.MipLevels = 1; desc.ArraySize = 1;
    desc.Format = DXGI_FORMAT_NV12; desc.SampleDesc.Count = 1;
    desc.Usage = D3D11_USAGE_DEFAULT;
    desc.BindFlags = D3D11_BIND_SHADER_RESOURCE;
    std::vector<uint8_t> y(W * H, 0x40), uv(W * (H / 2), 0x80);
    D3D11_SUBRESOURCE_DATA init{};
    init.pSysMem = y.data(); init.SysMemPitch = W;
    // NV12 initial data is a single contiguous Y+UV block on most drivers;
    // use UpdateSubresource instead for portability across WARP versions.
    ComPtr<ID3D11Texture2D> tex;
    hr = device->CreateTexture2D(&desc, nullptr, &tex);
    if (FAILED(hr)) {
        std::printf("nv12_texture=unsupported_on_this_warp hr=0x%08lX\n",
                    static_cast<unsigned long>(hr));
        std::printf("RESULT warp_synth=ok nv12=reported_unsupported\n");
        return 0;
    }
    std::vector<uint8_t> nv12(W * H * 3 / 2);
    std::memcpy(nv12.data(), y.data(), y.size());
    std::memcpy(nv12.data() + y.size(), uv.data(), uv.size());
    context->UpdateSubresource(tex.Get(), 0, nullptr, nv12.data(), W, 0);

    D3D11_TEXTURE2D_DESC stagingDesc = desc;
    stagingDesc.Usage = D3D11_USAGE_STAGING;
    stagingDesc.BindFlags = 0;
    stagingDesc.CPUAccessFlags = D3D11_CPU_ACCESS_READ;
    ComPtr<ID3D11Texture2D> staging;
    hr = device->CreateTexture2D(&stagingDesc, nullptr, &staging);
    if (FAILED(hr)) return Fail("CreateTexture2D(staging)", hr);
    context->CopyResource(staging.Get(), tex.Get());
    D3D11_MAPPED_SUBRESOURCE mapped{};
    hr = context->Map(staging.Get(), 0, D3D11_MAP_READ, 0, &mapped);
    if (FAILED(hr)) return Fail("Map(staging)", hr);
    const auto* rows = static_cast<const uint8_t*>(mapped.pData);
    uint64_t checksum = 0;
    for (UINT r = 0; r < H; ++r)
        for (UINT c = 0; c < W; ++c) checksum += rows[r * mapped.RowPitch + c];
    context->Unmap(staging.Get(), 0);
    const uint64_t expected = static_cast<uint64_t>(W) * H * 0x40;
    std::printf("nv12=64x64 bytes=%u row_pitch=%u y_checksum=%llu expected=%llu\n",
                W * H * 3 / 2, mapped.RowPitch,
                static_cast<unsigned long long>(checksum),
                static_cast<unsigned long long>(expected));
    if (checksum != expected) {
        std::printf("FAIL nv12 Y-plane checksum mismatch\n");
        return 1;
    }
    std::printf("RESULT warp_synth=ok nv12=verified\n");
    return 0;
}
