// uacam.cpp - "uAndroid Camera": a Windows 11 Media Foundation virtual camera source.
//
// Windows' camera service (Frame Server) loads this DLL whenever an app opens the camera
// (Windows Camera, Discord, Teams, browsers, OBS) and asks it for frames. The frames come
// from uAndroid Webcam through shared memory (shared.h). With no uAndroid Webcam running the
// camera shows black.
//
// Structure follows smourier's VCamSample (MIT, https://github.com/smourier/VCamSample),
// rewritten here without WIL and with the frame generator replaced by the shared-memory reader.

#include <windows.h>
#include <unknwn.h>
#include <initguid.h>
#include <mfapi.h>
#include <mfidl.h>
#include <mferror.h>
#include <mftransform.h>
#include <mfvirtualcamera.h>
#include <ks.h>
#include <ksproxy.h>
#include <ksmedia.h>
#include <propvarutil.h>
#include <sddl.h>
#include <wrl/client.h>
#include <winrt/base.h>

#include <cstdarg>
#include <cstdio>
#include <cstring>
#include <string>
#include <vector>

#include "shared.h"

#pragma comment(lib, "mfplat.lib")
#pragma comment(lib, "mfuuid.lib")
#pragma comment(lib, "mfsensorgroup.lib")
#pragma comment(lib, "propsys.lib")
#pragma comment(lib, "advapi32.lib")
#pragma comment(lib, "ole32.lib")
#pragma comment(lib, "runtimeobject.lib")

using Microsoft::WRL::ComPtr;

// {F9AC11BC-4487-4345-80AA-7F34B834C7AC}
static const GUID CLSID_UACam = {0xf9ac11bc, 0x4487, 0x4345, {0x80, 0xaa, 0x7f, 0x34, 0xb8, 0x34, 0xc7, 0xac}};
static HMODULE g_module;

// ------------------------------------------------------------------ trace
// Off unless %ProgramData%\uAndroid Camera\trace exists: then what the camera service asks for,
// and every failure with its line, goes to camera.log there (the service runs it unseen).
static int g_trace = -1;
static std::wstring g_traceFile;
static SRWLOCK g_traceLock = SRWLOCK_INIT;

static void Trace(const wchar_t* fmt, ...)
{
    if (g_trace < 0)
    {
        wchar_t dir[MAX_PATH];
        if (GetEnvironmentVariableW(L"ProgramData", dir, MAX_PATH))
        {
            std::wstring base = std::wstring(dir) + L"\\uAndroid Camera\\";
            g_traceFile = base + L"camera.log";
            g_trace = GetFileAttributesW((base + L"trace").c_str()) != INVALID_FILE_ATTRIBUTES;
        }
        else
            g_trace = 0;
    }
    if (!g_trace)
        return;
    wchar_t line[1024];
    va_list args;
    va_start(args, fmt);
    vswprintf_s(line, fmt, args);
    va_end(args);
    AcquireSRWLockExclusive(&g_traceLock);
    FILE* f = nullptr;
    if (_wfopen_s(&f, g_traceFile.c_str(), L"a, ccs=UTF-8") == 0 && f)
    {
        SYSTEMTIME t;
        GetLocalTime(&t);
        fwprintf(f, L"%02u:%02u:%02u.%03u [%lu] %s\n", t.wHour, t.wMinute, t.wSecond, t.wMilliseconds,
                 GetCurrentThreadId(), line);
        fclose(f);
    }
    ReleaseSRWLockExclusive(&g_traceLock);
}

#define RETURN_IF_FAILED(expr) do { HRESULT hr_ = (expr); if (FAILED(hr_)) { \
    Trace(L"%S:%d failed 0x%08lX: %S", __FUNCTION__, __LINE__, hr_, #expr); return hr_; } } while (0)
#define RETURN_IF_NULL(ptr) do { if (!(ptr)) return E_POINTER; } while (0)

// ------------------------------------------------------------------ IMFAttributes forwarding
// Every object here carries an attribute store; these forward the IMFAttributes methods to it.
#define UACAM_ATTRIBUTES(store)                                                                          \
    STDMETHODIMP GetItem(REFGUID k, PROPVARIANT* v) override { return store->GetItem(k, v); }            \
    STDMETHODIMP GetItemType(REFGUID k, MF_ATTRIBUTE_TYPE* t) override { return store->GetItemType(k, t); } \
    STDMETHODIMP CompareItem(REFGUID k, REFPROPVARIANT v, BOOL* r) override { return store->CompareItem(k, v, r); } \
    STDMETHODIMP Compare(IMFAttributes* t, MF_ATTRIBUTES_MATCH_TYPE m, BOOL* r) override { return store->Compare(t, m, r); } \
    STDMETHODIMP GetUINT32(REFGUID k, UINT32* v) override { return store->GetUINT32(k, v); }             \
    STDMETHODIMP GetUINT64(REFGUID k, UINT64* v) override { return store->GetUINT64(k, v); }             \
    STDMETHODIMP GetDouble(REFGUID k, double* v) override { return store->GetDouble(k, v); }             \
    STDMETHODIMP GetGUID(REFGUID k, GUID* v) override { return store->GetGUID(k, v); }                   \
    STDMETHODIMP GetStringLength(REFGUID k, UINT32* n) override { return store->GetStringLength(k, n); } \
    STDMETHODIMP GetString(REFGUID k, LPWSTR s, UINT32 c, UINT32* n) override { return store->GetString(k, s, c, n); } \
    STDMETHODIMP GetAllocatedString(REFGUID k, LPWSTR* s, UINT32* n) override { return store->GetAllocatedString(k, s, n); } \
    STDMETHODIMP GetBlobSize(REFGUID k, UINT32* n) override { return store->GetBlobSize(k, n); }         \
    STDMETHODIMP GetBlob(REFGUID k, UINT8* b, UINT32 c, UINT32* n) override { return store->GetBlob(k, b, c, n); } \
    STDMETHODIMP GetAllocatedBlob(REFGUID k, UINT8** b, UINT32* n) override { return store->GetAllocatedBlob(k, b, n); } \
    STDMETHODIMP GetUnknown(REFGUID k, REFIID i, LPVOID* p) override { return store->GetUnknown(k, i, p); } \
    STDMETHODIMP SetItem(REFGUID k, REFPROPVARIANT v) override { return store->SetItem(k, v); }          \
    STDMETHODIMP DeleteItem(REFGUID k) override { return store->DeleteItem(k); }                         \
    STDMETHODIMP DeleteAllItems() override { return store->DeleteAllItems(); }                           \
    STDMETHODIMP SetUINT32(REFGUID k, UINT32 v) override { return store->SetUINT32(k, v); }              \
    STDMETHODIMP SetUINT64(REFGUID k, UINT64 v) override { return store->SetUINT64(k, v); }              \
    STDMETHODIMP SetDouble(REFGUID k, double v) override { return store->SetDouble(k, v); }              \
    STDMETHODIMP SetGUID(REFGUID k, REFGUID v) override { return store->SetGUID(k, v); }                 \
    STDMETHODIMP SetString(REFGUID k, LPCWSTR v) override { return store->SetString(k, v); }             \
    STDMETHODIMP SetBlob(REFGUID k, const UINT8* b, UINT32 c) override { return store->SetBlob(k, b, c); } \
    STDMETHODIMP SetUnknown(REFGUID k, IUnknown* u) override { return store->SetUnknown(k, u); }         \
    STDMETHODIMP LockStore() override { return store->LockStore(); }                                     \
    STDMETHODIMP UnlockStore() override { return store->UnlockStore(); }                                 \
    STDMETHODIMP GetCount(UINT32* n) override { return store->GetCount(n); }                             \
    STDMETHODIMP GetItemByIndex(UINT32 i, GUID* k, PROPVARIANT* v) override { return store->GetItemByIndex(i, k, v); } \
    STDMETHODIMP CopyAllItems(IMFAttributes* d) override { return store->CopyAllItems(d); }

// C++/WinRT answers QueryInterface only for the interfaces listed in implements<>;
// these hand out a listed interface's pointer for one of its base interfaces.
template <typename Listed, typename T>
static int32_t give(T const* self, void** object) noexcept
{
    Listed* p = const_cast<T*>(self);
    p->AddRef();
    *object = p;
    return S_OK;
}

// ------------------------------------------------------------------ modes on offer

struct Mode
{
    UINT32 w, h, fps;
};

// The size uAndroid Webcam streams at (written by the app), so apps get its canvas first.
static Mode CanvasMode()
{
    Mode m{1920, 1080, 60};
    wchar_t dir[MAX_PATH];
    if (!GetEnvironmentVariableW(L"ProgramData", dir, MAX_PATH))
        return m;
    std::wstring path = std::wstring(dir) + L"\\uAndroid Camera\\canvas.txt";
    HANDLE f = CreateFileW(path.c_str(), GENERIC_READ, FILE_SHARE_READ | FILE_SHARE_WRITE, nullptr, OPEN_EXISTING, 0, nullptr);
    if (f == INVALID_HANDLE_VALUE)
        return m;
    char text[64] = {};
    DWORD got = 0;
    ReadFile(f, text, sizeof(text) - 1, &got, nullptr);
    CloseHandle(f);
    unsigned w = 0, h = 0, fps = 0;
    if (sscanf_s(text, "%u %u %u", &w, &h, &fps) == 3 && w >= 16 && h >= 16 && w <= UACAM_MAX_W &&
        h <= UACAM_MAX_H && w % 2 == 0 && h % 2 == 0 && fps >= 1 && fps <= 240)
    {
        m = {w, h, fps};
    }
    return m;
}

static std::vector<Mode> Modes()
{
    Mode canvas = CanvasMode();
    std::vector<Mode> list;
    auto add = [&](Mode m) {
        for (auto& x : list)
            if (x.w == m.w && x.h == m.h && x.fps == m.fps)
                return;
        list.push_back(m);
    };
    add(canvas);
    add({canvas.w, canvas.h, 30});
    add({1920, 1080, 60});
    add({1920, 1080, 30});
    add({1280, 720, 60});
    add({1280, 720, 30});
    add({640, 480, 30});
    return list;
}

static HRESULT MakeType(const GUID& subtype, Mode m, IMFMediaType** out)
{
    ComPtr<IMFMediaType> t;
    RETURN_IF_FAILED(MFCreateMediaType(&t));
    bool nv12 = subtype == MFVideoFormat_NV12;
    RETURN_IF_FAILED(t->SetGUID(MF_MT_MAJOR_TYPE, MFMediaType_Video));
    RETURN_IF_FAILED(t->SetGUID(MF_MT_SUBTYPE, subtype));
    RETURN_IF_FAILED(MFSetAttributeSize(t.Get(), MF_MT_FRAME_SIZE, m.w, m.h));
    RETURN_IF_FAILED(MFSetAttributeRatio(t.Get(), MF_MT_FRAME_RATE, m.fps, 1));
    RETURN_IF_FAILED(MFSetAttributeRatio(t.Get(), MF_MT_PIXEL_ASPECT_RATIO, 1, 1));
    RETURN_IF_FAILED(t->SetUINT32(MF_MT_INTERLACE_MODE, MFVideoInterlace_Progressive));
    RETURN_IF_FAILED(t->SetUINT32(MF_MT_ALL_SAMPLES_INDEPENDENT, TRUE));
    RETURN_IF_FAILED(t->SetUINT32(MF_MT_DEFAULT_STRIDE, nv12 ? m.w : m.w * 4));
    unsigned long long bits = (unsigned long long)m.w * m.h * (nv12 ? 12 : 32) * m.fps;
    RETURN_IF_FAILED(t->SetUINT32(MF_MT_AVG_BITRATE, bits > 0xFFFFFFFFull ? 0xFFFFFFFFu : (UINT32)bits));
    *out = t.Detach();
    return S_OK;
}

// ------------------------------------------------------------------ frames from uAndroid Webcam

class SharedFrames
{
    HANDLE _map = nullptr;
    UacamHeader* _hdr = nullptr;
    const uint8_t* _pixels = nullptr;
    ULONGLONG _retryAt = 0;
    std::vector<uint8_t> _bgra;     // the frame being handed out, W x H BGRA
    UINT32 _w = 0, _h = 0;
    bool _live = false;

    void Open()
    {
        if (_hdr || GetTickCount64() < _retryAt)
            return;
        _retryAt = GetTickCount64() + 1000;
        // The camera service may create the global section (it holds the privilege); every
        // other process opens it. Signed-in users may read and write it.
        PSECURITY_DESCRIPTOR sd = nullptr;
        ConvertStringSecurityDescriptorToSecurityDescriptorW(
            L"D:(A;;GA;;;SY)(A;;GA;;;LS)(A;;GA;;;BA)(A;;GRGW;;;IU)(A;;GRGW;;;AU)", SDDL_REVISION_1, &sd, nullptr);
        SECURITY_ATTRIBUTES sa{sizeof(sa), sd, FALSE};
        HANDLE map = CreateFileMappingW(INVALID_HANDLE_VALUE, &sa, PAGE_READWRITE, 0, UACAM_SIZE, UACAM_SHARED_GLOBAL);
        if (!map)
            map = OpenFileMappingW(FILE_MAP_READ | FILE_MAP_WRITE, FALSE, UACAM_SHARED_GLOBAL);
        if (!map)
            map = CreateFileMappingW(INVALID_HANDLE_VALUE, &sa, PAGE_READWRITE, 0, UACAM_SIZE, UACAM_SHARED_LOCAL);
        if (sd)
            LocalFree(sd);
        if (!map)
            return;
        void* view = MapViewOfFile(map, FILE_MAP_READ | FILE_MAP_WRITE, 0, 0, UACAM_SIZE);
        if (!view)
        {
            CloseHandle(map);
            return;
        }
        _map = map;
        _hdr = static_cast<UacamHeader*>(view);
        _pixels = static_cast<const uint8_t*>(view) + UACAM_HEADER;
        if (_hdr->magic != UACAM_MAGIC)     // a new section is all zeros
        {
            _hdr->version = UACAM_VERSION;
            _hdr->magic = UACAM_MAGIC;
        }
    }

    // nearest-neighbour scale to fill w x h (crops, never adds bars); only while sizes disagree
    static void ScaleFill(const uint8_t* src, UINT32 sw, UINT32 sh, uint8_t* dst, UINT32 dw, UINT32 dh)
    {
        double scale = (std::max)((double)dw / sw, (double)dh / sh);
        double ox = (sw - dw / scale) / 2, oy = (sh - dh / scale) / 2;
        std::vector<UINT32> xs(dw);
        for (UINT32 x = 0; x < dw; x++)
            xs[x] = (std::min)(sw - 1, (UINT32)(std::max)(0.0, ox + (x + 0.5) / scale));
        for (UINT32 y = 0; y < dh; y++)
        {
            UINT32 sy = (std::min)(sh - 1, (UINT32)(std::max)(0.0, oy + (y + 0.5) / scale));
            const uint32_t* row = reinterpret_cast<const uint32_t*>(src + (size_t)sy * sw * 4);
            uint32_t* out = reinterpret_cast<uint32_t*>(dst + (size_t)y * dw * 4);
            for (UINT32 x = 0; x < dw; x++)
                out[x] = row[xs[x]];
        }
    }

public:
    ~SharedFrames()
    {
        if (_hdr)
            UnmapViewOfFile(_hdr);
        if (_map)
            CloseHandle(_map);
    }

    // Copy the newest frame (as BGRA, W x H) into _bgra. Black while uAndroid Webcam is not sending.
    void Update(UINT32 w, UINT32 h, UINT32 fps)
    {
        Open();
        if (w != _w || h != _h)
        {
            _w = w;
            _h = h;
            _bgra.assign((size_t)w * h * 4, 0);
            _live = false;
        }
        bool fresh = false;
        if (_hdr)
        {
            _hdr->want_w = w;
            _hdr->want_h = h;
            _hdr->want_fps = fps;
            _hdr->reader_tick = (int64_t)GetTickCount64();
            int64_t age = (int64_t)GetTickCount64() - _hdr->writer_tick;
            for (int attempt = 0; attempt < 4 && age >= 0 && age < 2000; attempt++)
            {
                int64_t seq = _hdr->seq;
                if (seq & 1)                // mid-write: try again in a moment
                {
                    Sleep(1);
                    continue;
                }
                MemoryBarrier();
                UINT32 sw = _hdr->w, sh = _hdr->h;
                if (!sw || !sh || sw > UACAM_MAX_W || sh > UACAM_MAX_H)
                    break;
                if (sw == w && sh == h)
                    memcpy(_bgra.data(), _pixels, _bgra.size());
                else
                    ScaleFill(_pixels, sw, sh, _bgra.data(), w, h);
                MemoryBarrier();
                if (_hdr->seq == seq)
                {
                    fresh = true;
                    break;
                }
            }
            if (!fresh && (age < 0 || age >= 2000) && _live)
            {
                std::fill(_bgra.begin(), _bgra.end(), (uint8_t)0);     // the app stopped: black
                _live = false;
            }
        }
        _live = _live || fresh;
    }

    void WriteRGB32(uint8_t* dst, LONG pitch) const
    {
        for (UINT32 y = 0; y < _h; y++)
            memcpy(dst + (LONG_PTR)y * pitch, _bgra.data() + (size_t)y * _w * 4, (size_t)_w * 4);
    }

    // BT.601 limited range, 2x2 chroma
    void WriteNV12(uint8_t* dst, LONG pitch) const
    {
        const uint8_t* p = _bgra.data();
        for (UINT32 y = 0; y < _h; y++)
        {
            uint8_t* out = dst + (LONG_PTR)y * pitch;
            const uint8_t* in = p + (size_t)y * _w * 4;
            for (UINT32 x = 0; x < _w; x++, in += 4)
                out[x] = (uint8_t)(((66 * in[2] + 129 * in[1] + 25 * in[0] + 128) >> 8) + 16);
        }
        uint8_t* uv = dst + (LONG_PTR)pitch * _h;
        for (UINT32 y = 0; y + 1 < _h; y += 2)
        {
            uint8_t* out = uv + (LONG_PTR)(y / 2) * pitch;
            const uint8_t* a = p + (size_t)y * _w * 4;
            const uint8_t* b = a + (size_t)_w * 4;
            for (UINT32 x = 0; x + 1 < _w; x += 2)
            {
                int bl = a[x * 4] + a[x * 4 + 4] + b[x * 4] + b[x * 4 + 4];
                int g = a[x * 4 + 1] + a[x * 4 + 5] + b[x * 4 + 1] + b[x * 4 + 5];
                int r = a[x * 4 + 2] + a[x * 4 + 6] + b[x * 4 + 2] + b[x * 4 + 6];
                out[x] = (uint8_t)(((-38 * r - 74 * g + 112 * bl + 512) >> 10) + 128);
                out[x + 1] = (uint8_t)(((112 * r - 94 * g - 18 * bl + 512) >> 10) + 128);
            }
        }
    }
};

// ------------------------------------------------------------------ the stream

struct MediaStream : winrt::implements<MediaStream, IMFMediaStream2, IKsControl, IMFAttributes>
{
    UACAM_ATTRIBUTES(_attrs)

    HRESULT Initialize(IMFMediaSource* source, DWORD id)
    {
        _source = source;
        RETURN_IF_FAILED(MFCreateAttributes(&_attrs, 4));
        RETURN_IF_FAILED(_attrs->SetGUID(MF_DEVICESTREAM_STREAM_CATEGORY, PINNAME_VIDEO_CAPTURE));
        RETURN_IF_FAILED(_attrs->SetUINT32(MF_DEVICESTREAM_STREAM_ID, id));
        RETURN_IF_FAILED(_attrs->SetUINT32(MF_DEVICESTREAM_FRAMESERVER_SHARED, 1));
        RETURN_IF_FAILED(_attrs->SetUINT32(MF_DEVICESTREAM_ATTRIBUTE_FRAMESOURCE_TYPES, MFFrameSourceTypes_Color));
        RETURN_IF_FAILED(MFCreateEventQueue(&_queue));

        std::vector<IMFMediaType*> types;
        for (auto m : Modes())
        {
            for (const GUID* sub : {&MFVideoFormat_NV12, &MFVideoFormat_RGB32})
            {
                IMFMediaType* t = nullptr;
                if (SUCCEEDED(MakeType(*sub, m, &t)))
                    types.push_back(t);
            }
        }
        HRESULT hr = MFCreateStreamDescriptor(id, (DWORD)types.size(), types.data(), &_descriptor);
        if (SUCCEEDED(hr))
        {
            ComPtr<IMFMediaTypeHandler> handler;
            hr = _descriptor->GetMediaTypeHandler(&handler);
            if (SUCCEEDED(hr))
                hr = handler->SetCurrentMediaType(types[0]);
        }
        for (auto t : types)
            t->Release();
        return hr;
    }

    HRESULT Start(IMFMediaType* type)
    {
        Trace(L"stream Start type=%p allocator=%p", type, _allocator.Get());
        winrt::slim_lock_guard lock(_lock);
        if (!_queue)
            return MF_E_SHUTDOWN;
        ComPtr<IMFMediaType> current = type;
        if (!current)
        {
            ComPtr<IMFMediaTypeHandler> handler;
            RETURN_IF_FAILED(_descriptor->GetMediaTypeHandler(&handler));
            RETURN_IF_FAILED(handler->GetCurrentMediaType(&current));
        }
        RETURN_IF_FAILED(current->GetGUID(MF_MT_SUBTYPE, &_format));
        RETURN_IF_FAILED(MFGetAttributeSize(current.Get(), MF_MT_FRAME_SIZE, &_width, &_height));
        UINT32 num = 30, den = 1;
        MFGetAttributeRatio(current.Get(), MF_MT_FRAME_RATE, &num, &den);
        _fps = den ? (std::max)(1u, num / den) : 30;
        if (!_allocator)        // no allocator handed over (e.g. a plain source reader): make one
            RETURN_IF_FAILED(MFCreateVideoSampleAllocatorEx(IID_PPV_ARGS(&_allocator)));
        RETURN_IF_FAILED(_allocator->InitializeSampleAllocator(10, current.Get()));
        _state = MF_STREAM_STATE_RUNNING;
        Trace(L"stream started %s %ux%u @%u", _format == MFVideoFormat_NV12 ? L"NV12" : L"RGB32", _width, _height, _fps);
        return _queue->QueueEventParamVar(MEStreamStarted, GUID_NULL, S_OK, nullptr);
    }

    HRESULT Stop()
    {
        Trace(L"stream Stop");
        winrt::slim_lock_guard lock(_lock);
        if (!_queue)
            return MF_E_SHUTDOWN;
        if (_allocator)
            _allocator->UninitializeSampleAllocator();
        _state = MF_STREAM_STATE_STOPPED;
        return _queue->QueueEventParamVar(MEStreamStopped, GUID_NULL, S_OK, nullptr);
    }

    void Shutdown()
    {
        winrt::slim_lock_guard lock(_lock);
        if (_queue)
            _queue->Shutdown();
        _queue = nullptr;
        _descriptor = nullptr;
        _source = nullptr;
        _allocator = nullptr;
    }

    HRESULT SetAllocator(IUnknown* allocator)
    {
        Trace(L"SetDefaultAllocator %p (state %d)", allocator, (int)_state);
        RETURN_IF_NULL(allocator);
        winrt::slim_lock_guard lock(_lock);
        _allocator = nullptr;
        return allocator->QueryInterface(IID_PPV_ARGS(&_allocator));
    }

    // IMFMediaEventGenerator
    STDMETHODIMP BeginGetEvent(IMFAsyncCallback* cb, IUnknown* state) override
    {
        winrt::slim_lock_guard lock(_lock);
        return _queue ? _queue->BeginGetEvent(cb, state) : MF_E_SHUTDOWN;
    }
    STDMETHODIMP EndGetEvent(IMFAsyncResult* result, IMFMediaEvent** event) override
    {
        RETURN_IF_NULL(event);
        *event = nullptr;
        winrt::slim_lock_guard lock(_lock);
        return _queue ? _queue->EndGetEvent(result, event) : MF_E_SHUTDOWN;
    }
    STDMETHODIMP GetEvent(DWORD flags, IMFMediaEvent** event) override
    {
        RETURN_IF_NULL(event);
        *event = nullptr;
        ComPtr<IMFMediaEventQueue> queue;
        {
            winrt::slim_lock_guard lock(_lock);
            queue = _queue;
        }
        return queue ? queue->GetEvent(flags, event) : MF_E_SHUTDOWN;      // may block: no lock held
    }
    STDMETHODIMP QueueEvent(MediaEventType met, REFGUID ext, HRESULT status, const PROPVARIANT* value) override
    {
        winrt::slim_lock_guard lock(_lock);
        return _queue ? _queue->QueueEventParamVar(met, ext, status, value) : MF_E_SHUTDOWN;
    }

    // IMFMediaStream
    STDMETHODIMP GetMediaSource(IMFMediaSource** source) override
    {
        RETURN_IF_NULL(source);
        *source = nullptr;
        winrt::slim_lock_guard lock(_lock);
        if (!_source)
            return MF_E_SHUTDOWN;
        return _source.CopyTo(source);
    }
    STDMETHODIMP GetStreamDescriptor(IMFStreamDescriptor** descriptor) override
    {
        RETURN_IF_NULL(descriptor);
        *descriptor = nullptr;
        winrt::slim_lock_guard lock(_lock);
        if (!_descriptor)
            return MF_E_SHUTDOWN;
        return _descriptor.CopyTo(descriptor);
    }
    STDMETHODIMP RequestSample(IUnknown* token) override
    {
        if (_requests++ < 3)
            Trace(L"RequestSample #%u state %d", _requests, (int)_state);
        // paced like a real camera: an app asking as fast as it can would otherwise get
        // hundreds of frames a second (and burn a core copying them)
        LONGLONG period = 10000000LL / (_fps ? _fps : 30), now = MFGetSystemTime();
        if (_due > now && _due - now <= period)
            Sleep((DWORD)((_due - now) / 10000));
        now = MFGetSystemTime();
        _due = (_due + period > now && _due + period - now <= period) ? _due + period : now + period;
        winrt::slim_lock_guard lock(_lock);
        if (!_queue || !_allocator)
            return MF_E_SHUTDOWN;
        if (_state != MF_STREAM_STATE_RUNNING)
        {
            Trace(L"RequestSample while not running");
            return MF_E_MEDIA_SOURCE_WRONGSTATE;
        }

        ComPtr<IMFSample> sample;
        RETURN_IF_FAILED(_allocator->AllocateSample(&sample));
        RETURN_IF_FAILED(sample->SetSampleTime(MFGetSystemTime()));
        RETURN_IF_FAILED(sample->SetSampleDuration(10000000LL / _fps));

        _frames.Update(_width, _height, _fps);
        bool nv12 = _format == MFVideoFormat_NV12;
        ComPtr<IMFMediaBuffer> buffer;
        RETURN_IF_FAILED(sample->GetBufferByIndex(0, &buffer));
        ComPtr<IMF2DBuffer2> buffer2d;
        if (SUCCEEDED(buffer.As(&buffer2d)))
        {
            BYTE *scanline = nullptr, *start = nullptr;
            LONG pitch = 0;
            DWORD length = 0;
            RETURN_IF_FAILED(buffer2d->Lock2DSize(MF2DBuffer_LockFlags_Write, &scanline, &pitch, &start, &length));
            if (nv12)
                _frames.WriteNV12(scanline, pitch);
            else
                _frames.WriteRGB32(scanline, pitch);
            buffer2d->Unlock2D();
        }
        else
        {
            BYTE* data = nullptr;
            DWORD max = 0;
            RETURN_IF_FAILED(buffer->Lock(&data, &max, nullptr));
            DWORD size = nv12 ? _width * _height * 3 / 2 : _width * _height * 4;
            if (max >= size)
            {
                if (nv12)
                    _frames.WriteNV12(data, (LONG)_width);
                else
                    _frames.WriteRGB32(data, (LONG)_width * 4);
            }
            buffer->Unlock();
            RETURN_IF_FAILED(buffer->SetCurrentLength(size));
        }

        if (token)
            RETURN_IF_FAILED(sample->SetUnknown(MFSampleExtension_Token, token));
        return _queue->QueueEventParamUnk(MEMediaSample, GUID_NULL, S_OK, sample.Get());
    }

    // IMFMediaStream2
    STDMETHODIMP SetStreamState(MF_STREAM_STATE value) override
    {
        Trace(L"SetStreamState %d -> %d", (int)_state, (int)value);
        if (value == _state)
            return S_OK;
        switch (value)
        {
        case MF_STREAM_STATE_PAUSED:
            if (_state != MF_STREAM_STATE_RUNNING)
                return MF_E_INVALID_STATE_TRANSITION;
            _state = value;
            return S_OK;
        case MF_STREAM_STATE_RUNNING:
            return Start(nullptr);
        case MF_STREAM_STATE_STOPPED:
            return Stop();
        default:
            return MF_E_INVALID_STATE_TRANSITION;
        }
    }
    STDMETHODIMP GetStreamState(MF_STREAM_STATE* value) override
    {
        RETURN_IF_NULL(value);
        *value = _state;
        return S_OK;
    }

    // IKsControl: no camera controls
    STDMETHODIMP_(NTSTATUS) KsProperty(PKSPROPERTY, ULONG, LPVOID, ULONG, ULONG*) override { return HRESULT_FROM_WIN32(ERROR_SET_NOT_FOUND); }
    STDMETHODIMP_(NTSTATUS) KsMethod(PKSMETHOD, ULONG, LPVOID, ULONG, ULONG*) override { return HRESULT_FROM_WIN32(ERROR_SET_NOT_FOUND); }
    STDMETHODIMP_(NTSTATUS) KsEvent(PKSEVENT, ULONG, LPVOID, ULONG, ULONG*) override { return HRESULT_FROM_WIN32(ERROR_SET_NOT_FOUND); }

    int32_t query_interface_tearoff(winrt::guid const& id, void** object) const noexcept override
    {
        if (id == winrt::guid_of<IMFMediaStream>() || id == winrt::guid_of<IMFMediaEventGenerator>())
            return give<IMFMediaStream2>(this, object);
        return E_NOINTERFACE;
    }

private:
    winrt::slim_mutex _lock;
    ComPtr<IMFAttributes> _attrs;
    ComPtr<IMFMediaEventQueue> _queue;
    ComPtr<IMFStreamDescriptor> _descriptor;
    ComPtr<IMFMediaSource> _source;
    ComPtr<IMFVideoSampleAllocatorEx> _allocator;
    MF_STREAM_STATE _state = MF_STREAM_STATE_STOPPED;
    GUID _format = MFVideoFormat_NV12;
    UINT32 _width = 1920, _height = 1080, _fps = 30;
    UINT32 _requests = 0;
    LONGLONG _due = 0;              // when the next frame is due (100 ns units)
    SharedFrames _frames;
};

// ------------------------------------------------------------------ the source

struct MediaSource : winrt::implements<MediaSource, IMFMediaSourceEx, IMFGetService, IKsControl,
                                       IMFSampleAllocatorControl, IMFAttributes>
{
    UACAM_ATTRIBUTES(_attrs)

    HRESULT Initialize(IMFAttributes* attributes)
    {
        RETURN_IF_FAILED(MFCreateAttributes(&_attrs, 4));
        if (attributes)
            RETURN_IF_FAILED(attributes->CopyAllItems(_attrs.Get()));

        ComPtr<IMFSensorProfileCollection> profiles;
        ComPtr<IMFSensorProfile> profile;
        RETURN_IF_FAILED(MFCreateSensorProfileCollection(&profiles));
        RETURN_IF_FAILED(MFCreateSensorProfile(KSCAMERAPROFILE_Legacy, 0, nullptr, &profile));
        RETURN_IF_FAILED(profile->AddProfileFilter(0, L"((RES==;FRT<=30,1;SUT==))"));
        RETURN_IF_FAILED(profiles->AddProfile(profile.Get()));
        RETURN_IF_FAILED(MFCreateSensorProfile(KSCAMERAPROFILE_HighFrameRate, 0, nullptr, &profile));
        RETURN_IF_FAILED(profile->AddProfileFilter(0, L"((RES==;FRT>=60,1;SUT==))"));
        RETURN_IF_FAILED(profiles->AddProfile(profile.Get()));
        RETURN_IF_FAILED(_attrs->SetUnknown(MF_DEVICEMFT_SENSORPROFILE_COLLECTION, profiles.Get()));

        _stream = winrt::make_self<MediaStream>();
        RETURN_IF_FAILED(_stream->Initialize(this, 0));
        ComPtr<IMFStreamDescriptor> desc;
        RETURN_IF_FAILED(_stream->GetStreamDescriptor(&desc));
        IMFStreamDescriptor* list[] = {desc.Get()};
        RETURN_IF_FAILED(MFCreatePresentationDescriptor(1, list, &_descriptor));
        RETURN_IF_FAILED(_descriptor->SelectStream(0));     // the one stream is on by default
        return MFCreateEventQueue(&_queue);
    }

    // IMFMediaEventGenerator
    STDMETHODIMP BeginGetEvent(IMFAsyncCallback* cb, IUnknown* state) override
    {
        winrt::slim_lock_guard lock(_lock);
        return _queue ? _queue->BeginGetEvent(cb, state) : MF_E_SHUTDOWN;
    }
    STDMETHODIMP EndGetEvent(IMFAsyncResult* result, IMFMediaEvent** event) override
    {
        RETURN_IF_NULL(event);
        *event = nullptr;
        winrt::slim_lock_guard lock(_lock);
        return _queue ? _queue->EndGetEvent(result, event) : MF_E_SHUTDOWN;
    }
    STDMETHODIMP GetEvent(DWORD flags, IMFMediaEvent** event) override
    {
        RETURN_IF_NULL(event);
        *event = nullptr;
        ComPtr<IMFMediaEventQueue> queue;
        {
            winrt::slim_lock_guard lock(_lock);
            queue = _queue;
        }
        return queue ? queue->GetEvent(flags, event) : MF_E_SHUTDOWN;
    }
    STDMETHODIMP QueueEvent(MediaEventType met, REFGUID ext, HRESULT status, const PROPVARIANT* value) override
    {
        winrt::slim_lock_guard lock(_lock);
        return _queue ? _queue->QueueEventParamVar(met, ext, status, value) : MF_E_SHUTDOWN;
    }

    // IMFMediaSource
    STDMETHODIMP CreatePresentationDescriptor(IMFPresentationDescriptor** pd) override
    {
        RETURN_IF_NULL(pd);
        *pd = nullptr;
        winrt::slim_lock_guard lock(_lock);
        return _descriptor ? _descriptor->Clone(pd) : MF_E_SHUTDOWN;
    }
    STDMETHODIMP GetCharacteristics(DWORD* chars) override
    {
        RETURN_IF_NULL(chars);
        *chars = MFMEDIASOURCE_IS_LIVE;
        return S_OK;
    }
    STDMETHODIMP Pause() override { return MF_E_INVALID_STATE_TRANSITION; }
    STDMETHODIMP Shutdown() override
    {
        winrt::slim_lock_guard lock(_lock);
        if (!_queue)
            return MF_E_SHUTDOWN;
        _queue->Shutdown();
        _queue = nullptr;
        if (_stream)
            _stream->Shutdown();
        _descriptor = nullptr;
        return S_OK;
    }
    STDMETHODIMP Start(IMFPresentationDescriptor* pd, const GUID* timeFormat, const PROPVARIANT* start) override
    {
        Trace(L"source Start");
        RETURN_IF_NULL(pd);
        if (timeFormat && *timeFormat != GUID_NULL)
            return MF_E_UNSUPPORTED_TIME_FORMAT;
        winrt::slim_lock_guard lock(_lock);
        if (!_queue || !_descriptor)
            return MF_E_SHUTDOWN;

        DWORD count = 0;
        RETURN_IF_FAILED(pd->GetStreamDescriptorCount(&count));
        for (DWORD i = 0; i < count; i++)
        {
            BOOL selected = FALSE;
            ComPtr<IMFStreamDescriptor> desc;
            RETURN_IF_FAILED(pd->GetStreamDescriptorByIndex(i, &selected, &desc));
            MF_STREAM_STATE state = MF_STREAM_STATE_STOPPED;
            _stream->GetStreamState(&state);
            if (selected)
            {
                RETURN_IF_FAILED(_descriptor->SelectStream(0));
                ComPtr<IUnknown> unk;
                RETURN_IF_FAILED(_stream->QueryInterface(IID_PPV_ARGS(&unk)));
                RETURN_IF_FAILED(_queue->QueueEventParamUnk(state == MF_STREAM_STATE_STOPPED ? MENewStream : MEUpdatedStream,
                                                           GUID_NULL, S_OK, unk.Get()));
                ComPtr<IMFMediaTypeHandler> handler;
                ComPtr<IMFMediaType> type;
                RETURN_IF_FAILED(desc->GetMediaTypeHandler(&handler));
                RETURN_IF_FAILED(handler->GetCurrentMediaType(&type));
                RETURN_IF_FAILED(_stream->Start(type.Get()));
            }
            else if (state != MF_STREAM_STATE_STOPPED)
            {
                RETURN_IF_FAILED(_descriptor->DeselectStream(0));
                RETURN_IF_FAILED(_stream->Stop());
            }
        }
        PROPVARIANT time;
        InitPropVariantFromInt64(MFGetSystemTime(), &time);
        HRESULT hr = _queue->QueueEventParamVar(MESourceStarted, GUID_NULL, S_OK, &time);
        PropVariantClear(&time);
        return hr;
    }
    STDMETHODIMP Stop() override
    {
        Trace(L"source Stop");
        winrt::slim_lock_guard lock(_lock);
        if (!_queue || !_descriptor)
            return MF_E_SHUTDOWN;
        RETURN_IF_FAILED(_stream->Stop());
        RETURN_IF_FAILED(_descriptor->DeselectStream(0));
        PROPVARIANT time;
        InitPropVariantFromInt64(MFGetSystemTime(), &time);
        HRESULT hr = _queue->QueueEventParamVar(MESourceStopped, GUID_NULL, S_OK, &time);
        PropVariantClear(&time);
        return hr;
    }

    // IMFMediaSourceEx
    STDMETHODIMP GetSourceAttributes(IMFAttributes** attrs) override
    {
        RETURN_IF_NULL(attrs);
        return QueryInterface(IID_PPV_ARGS(attrs));
    }
    STDMETHODIMP GetStreamAttributes(DWORD id, IMFAttributes** attrs) override
    {
        RETURN_IF_NULL(attrs);
        *attrs = nullptr;
        if (id != 0 || !_stream)
            return MF_E_INVALIDSTREAMNUMBER;
        return _stream->QueryInterface(IID_PPV_ARGS(attrs));
    }
    STDMETHODIMP SetD3DManager(IUnknown* m) override
    {
        Trace(L"SetD3DManager %p", m);
        return S_OK;        // frames are made on the CPU
    }

    // IMFGetService
    STDMETHODIMP GetService(REFGUID service, REFIID, LPVOID* object) override
    {
        Trace(L"GetService {%08lX-...}", service.Data1);
        if (object)
            *object = nullptr;
        return MF_E_UNSUPPORTED_SERVICE;
    }

    // IMFSampleAllocatorControl
    STDMETHODIMP SetDefaultAllocator(DWORD id, IUnknown* allocator) override
    {
        if (id != 0 || !_stream)
            return MF_E_INVALIDSTREAMNUMBER;
        return _stream->SetAllocator(allocator);
    }
    STDMETHODIMP GetAllocatorUsage(DWORD id, DWORD* inputId, MFSampleAllocatorUsage* usage) override
    {
        Trace(L"GetAllocatorUsage %lu", id);
        RETURN_IF_NULL(inputId);
        RETURN_IF_NULL(usage);
        if (id != 0)
            return MF_E_INVALIDSTREAMNUMBER;
        *inputId = id;
        *usage = MFSampleAllocatorUsage_UsesProvidedAllocator;
        return S_OK;
    }

    // IKsControl: no camera controls
    STDMETHODIMP_(NTSTATUS) KsProperty(PKSPROPERTY p, ULONG, LPVOID, ULONG, ULONG*) override
    {
        if (p)
            Trace(L"source KsProperty {%08lX-...} id %lu flags %lu", p->Set.Data1, p->Id, p->Flags);
        return HRESULT_FROM_WIN32(ERROR_SET_NOT_FOUND);
    }
    STDMETHODIMP_(NTSTATUS) KsMethod(PKSMETHOD, ULONG, LPVOID, ULONG, ULONG*) override { return HRESULT_FROM_WIN32(ERROR_SET_NOT_FOUND); }
    STDMETHODIMP_(NTSTATUS) KsEvent(PKSEVENT, ULONG, LPVOID, ULONG, ULONG*) override { return HRESULT_FROM_WIN32(ERROR_SET_NOT_FOUND); }

    int32_t query_interface_tearoff(winrt::guid const& id, void** object) const noexcept override
    {
        if (id == winrt::guid_of<IMFMediaSource>() || id == winrt::guid_of<IMFMediaEventGenerator>())
            return give<IMFMediaSourceEx>(this, object);
        return E_NOINTERFACE;
    }

private:
    winrt::slim_mutex _lock;
    ComPtr<IMFAttributes> _attrs;
    ComPtr<IMFMediaEventQueue> _queue;
    ComPtr<IMFPresentationDescriptor> _descriptor;
    winrt::com_ptr<MediaStream> _stream;
};

// ------------------------------------------------------------------ what Windows activates

struct Activator : winrt::implements<Activator, IMFActivate>
{
    UACAM_ATTRIBUTES(_attrs)

    HRESULT Initialize()
    {
        RETURN_IF_FAILED(MFCreateAttributes(&_attrs, 2));
        RETURN_IF_FAILED(_attrs->SetUINT32(MF_VIRTUALCAMERA_PROVIDE_ASSOCIATED_CAMERA_SOURCES, 1));
        RETURN_IF_FAILED(_attrs->SetGUID(MFT_TRANSFORM_CLSID_Attribute, CLSID_UACam));
        _source = winrt::make_self<MediaSource>();
        return _source->Initialize(_attrs.Get());
    }

    STDMETHODIMP ActivateObject(REFIID riid, void** ppv) override
    {
        Trace(L"ActivateObject (process %lu)", GetCurrentProcessId());
        RETURN_IF_NULL(ppv);
        *ppv = nullptr;
        if (!_source)
            return MF_E_SHUTDOWN;
        return _source->QueryInterface(riid, ppv);
    }
    STDMETHODIMP ShutdownObject() override { return S_OK; }
    STDMETHODIMP DetachObject() override
    {
        _source = nullptr;
        return S_OK;
    }

    int32_t query_interface_tearoff(winrt::guid const& id, void** object) const noexcept override
    {
        if (id == winrt::guid_of<IMFAttributes>())
            return give<IMFActivate>(this, object);
        return E_NOINTERFACE;
    }

private:
    ComPtr<IMFAttributes> _attrs;
    winrt::com_ptr<MediaSource> _source;
};

struct ClassFactory : winrt::implements<ClassFactory, IClassFactory>
{
    STDMETHODIMP CreateInstance(IUnknown* outer, REFIID riid, void** result) noexcept override
    {
        RETURN_IF_NULL(result);
        *result = nullptr;
        if (outer)
            return CLASS_E_NOAGGREGATION;
        auto activator = winrt::make_self<Activator>();
        RETURN_IF_FAILED(activator->Initialize());
        return activator->QueryInterface(riid, result);
    }
    STDMETHODIMP LockServer(BOOL) noexcept override { return S_OK; }
};

// ------------------------------------------------------------------ DLL entry points

BOOL APIENTRY DllMain(HMODULE module, DWORD reason, LPVOID)
{
    if (reason == DLL_PROCESS_ATTACH)
    {
        g_module = module;
        DisableThreadLibraryCalls(module);
    }
    return TRUE;
}

STDAPI DllCanUnloadNow()
{
    return winrt::get_module_lock() ? S_FALSE : S_OK;
}

STDAPI DllGetClassObject(REFCLSID clsid, REFIID riid, void** ppv)
{
    RETURN_IF_NULL(ppv);
    *ppv = nullptr;
    if (clsid != CLSID_UACam)
        return CLASS_E_CLASSNOTAVAILABLE;
    return winrt::make_self<ClassFactory>()->QueryInterface(riid, ppv);
}

static std::wstring ClsidKey()
{
    wchar_t clsid[64];
    StringFromGUID2(CLSID_UACam, clsid, 64);
    return std::wstring(L"Software\\Classes\\CLSID\\") + clsid;
}

// A virtual camera source must be registered machine-wide: the camera service reads HKLM only.
STDAPI DllRegisterServer()
{
    wchar_t path[MAX_PATH];
    if (!GetModuleFileNameW(g_module, path, MAX_PATH))
        return HRESULT_FROM_WIN32(GetLastError());
    HKEY key = nullptr;
    std::wstring sub = ClsidKey() + L"\\InprocServer32";
    LONG r = RegCreateKeyExW(HKEY_LOCAL_MACHINE, sub.c_str(), 0, nullptr, 0, KEY_WRITE, nullptr, &key, nullptr);
    if (r != ERROR_SUCCESS)
        return HRESULT_FROM_WIN32(r);
    r = RegSetValueExW(key, nullptr, 0, REG_SZ, (const BYTE*)path, (DWORD)((wcslen(path) + 1) * sizeof(wchar_t)));
    if (r == ERROR_SUCCESS)
        r = RegSetValueExW(key, L"ThreadingModel", 0, REG_SZ, (const BYTE*)L"Both", 5 * sizeof(wchar_t));
    RegCloseKey(key);
    return HRESULT_FROM_WIN32(r);
}

STDAPI DllUnregisterServer()
{
    LONG r = RegDeleteTreeW(HKEY_LOCAL_MACHINE, ClsidKey().c_str());
    return (r == ERROR_SUCCESS || r == ERROR_FILE_NOT_FOUND) ? S_OK : HRESULT_FROM_WIN32(r);
}
