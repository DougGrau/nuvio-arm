#pragma once

// MinGW provides WRL's ComPtr but not its Callback factory. These WebView2
// handlers are ordinary IUnknown interfaces with one Invoke method; keep their
// COM ownership identical to WRL::Callback when cross-compiling with LLVM-MinGW.
#include <atomic>
#include <new>
#include <type_traits>
#include <utility>
#include <wrl/client.h>

namespace nuvio {
template <typename Interface, typename Function, typename Method>
class ComCallback;

template <typename Interface, typename Function, typename... Arguments>
class ComCallback<Interface, Function, HRESULT (STDMETHODCALLTYPE Interface::*)(Arguments...)>
    final : public Interface {
public:
    explicit ComCallback(Function function) : function_(std::move(function)) {}

    HRESULT STDMETHODCALLTYPE QueryInterface(REFIID iid, void **result) override {
        if (result == nullptr) return E_POINTER;
        *result = nullptr;
        if (IsEqualIID(iid, __uuidof(IUnknown)) || IsEqualIID(iid, __uuidof(Interface))) {
            *result = static_cast<Interface *>(this);
            AddRef();
            return S_OK;
        }
        return E_NOINTERFACE;
    }

    ULONG STDMETHODCALLTYPE AddRef() override { return ++references_; }

    ULONG STDMETHODCALLTYPE Release() override {
        const ULONG remaining = --references_;
        if (remaining == 0) delete this;
        return remaining;
    }

    HRESULT STDMETHODCALLTYPE Invoke(Arguments... arguments) override {
        // A C++ exception must never cross a COM callback boundary.
        try {
            return function_(std::forward<Arguments>(arguments)...);
        } catch (...) {
            return E_FAIL;
        }
    }

private:
    std::atomic<ULONG> references_{1};
    Function function_;
};

template <typename Interface, typename Function>
Microsoft::WRL::ComPtr<Interface> Callback(Function &&function) {
    using Handler = ComCallback<Interface, std::decay_t<Function>, decltype(&Interface::Invoke)>;
    Microsoft::WRL::ComPtr<Interface> result;
    result.Attach(new Handler(std::forward<Function>(function)));
    return result;
}
}  // namespace nuvio
