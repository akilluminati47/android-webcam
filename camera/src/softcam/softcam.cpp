#include "softcam.h"

#include <olectl.h>
#include <initguid.h>

#include <softcamcore/DShowSoftcam.h>
#include <softcamcore/SenderAPI.h>


// uAndroid Webcam: its own class ID, so it never collides with other softcam-based cameras.
// {8C9D5F64-44C6-4B6B-A72D-6924BD48A8DA}
DEFINE_GUID(CLSID_DShowSoftcam,
0x8c9d5f64, 0x44c6, 0x4b6b, 0xa7, 0x2d, 0x69, 0x24, 0xbd, 0x48, 0xa8, 0xda);


namespace {

// Setup data

const wchar_t FILTER_NAME[] = L"uAndroid Camera";   // the name camera apps show
const GUID &FILTER_CLASSID = CLSID_DShowSoftcam;

const AMOVIESETUP_MEDIATYPE s_pin_types[] =
{
    {
        &MEDIATYPE_Video,       // Major type
        &MEDIASUBTYPE_NULL      // Minor type
    }
};

const AMOVIESETUP_PIN s_pins[] =
{
    {
        const_cast<LPWSTR>(L"Output"),  // Pin string name
        FALSE,                  // Is it rendered
        TRUE,                   // Is it an output
        FALSE,                  // Can we have none
        FALSE,                  // Can we have many
        &CLSID_NULL,            // Connects to filter
        NULL,                   // Connects to pin
        1,                      // Number of types
        s_pin_types             // Pin details
    }
};

const REGFILTER2 s_reg_filter2 =
{
    1,
    MERIT_DO_NOT_USE,
    1,
    s_pins
};

CUnknown * WINAPI CreateSoftcamInstance(LPUNKNOWN lpunk, HRESULT *phr)
{
    return softcam::Softcam::CreateInstance(lpunk, FILTER_CLASSID, phr);
}

} // namespace

// COM global table of objects in this dll

CFactoryTemplate g_Templates[] =
{
    {
        FILTER_NAME,
        &FILTER_CLASSID,
        &CreateSoftcamInstance,
        NULL,
        nullptr
    }
};
int g_cTemplates = sizeof(g_Templates) / sizeof(g_Templates[0]);


STDAPI DllRegisterServer()
{
    HRESULT hr = AMovieDllRegisterServer2(TRUE);
    if (FAILED(hr))
    {
        return hr;
    }
    hr = CoInitialize(nullptr);
    if (FAILED(hr))
    {
        return hr;
    }
    do
    {
        IFilterMapper2 *pFM2 = nullptr;
        hr = CoCreateInstance(
                CLSID_FilterMapper2, nullptr, CLSCTX_INPROC_SERVER,
                IID_IFilterMapper2, (void**)&pFM2);
        if (FAILED(hr))
        {
            break;
        }
        pFM2->UnregisterFilter(
                &CLSID_VideoInputDeviceCategory,
                0,
                FILTER_CLASSID);
        hr = pFM2->RegisterFilter(
                FILTER_CLASSID,
                FILTER_NAME,
                0,
                &CLSID_VideoInputDeviceCategory,
                FILTER_NAME,
                &s_reg_filter2);
        pFM2->Release();
    } while (0);
    CoFreeUnusedLibraries();
    CoUninitialize();
    return hr;
}

STDAPI DllUnregisterServer()
{
    HRESULT hr = AMovieDllRegisterServer2(FALSE);
    if (FAILED(hr))
    {
        return hr;
    }
    hr = CoInitialize(nullptr);
    if (FAILED(hr))
    {
        return hr;
    }
    do
    {
        IFilterMapper2 *pFM2 = nullptr;
        hr = CoCreateInstance(
                CLSID_FilterMapper2, nullptr, CLSCTX_INPROC_SERVER,
                IID_IFilterMapper2, (void**)&pFM2);
        if (FAILED(hr))
        {
            break;
        }
        hr = pFM2->UnregisterFilter(
                &CLSID_VideoInputDeviceCategory,
                FILTER_NAME,
                FILTER_CLASSID);
        pFM2->Release();
    } while (0);
    CoFreeUnusedLibraries();
    CoUninitialize();
    return hr;
}

// uAndroid Webcam: registration for the current user only, so no administrator rights are
// needed. The filter mapper is created first (from the normal registry), then
// HKEY_CLASSES_ROOT is pointed at HKCU\Software\Classes for the writes. Camera
// apps running as this user see the camera; elevated apps ignore per-user classes.
namespace {

HRESULT registerForUser(bool install)
{
    HRESULT hr_init = CoInitialize(nullptr);
    IFilterMapper2 *pFM2 = nullptr;
    HRESULT hr = CoCreateInstance(
            CLSID_FilterMapper2, nullptr, CLSCTX_INPROC_SERVER,
            IID_IFilterMapper2, (void**)&pFM2);
    if (SUCCEEDED(hr))
    {
        HKEY classes = nullptr;
        LONG r = RegCreateKeyExW(HKEY_CURRENT_USER, L"Software\\Classes", 0, nullptr, 0,
                                 KEY_ALL_ACCESS, nullptr, &classes, nullptr);
        if (r == ERROR_SUCCESS)
        {
            r = RegOverridePredefKey(HKEY_CLASSES_ROOT, classes);
        }
        if (r != ERROR_SUCCESS)
        {
            hr = HRESULT_FROM_WIN32(r);
        }
        else
        {
            if (install)
            {
                hr = AMovieDllRegisterServer2(TRUE);
                if (SUCCEEDED(hr))
                {
                    pFM2->UnregisterFilter(&CLSID_VideoInputDeviceCategory, 0, FILTER_CLASSID);
                    hr = pFM2->RegisterFilter(FILTER_CLASSID, FILTER_NAME, 0,
                                              &CLSID_VideoInputDeviceCategory, FILTER_NAME,
                                              &s_reg_filter2);
                }
            }
            else
            {
                pFM2->UnregisterFilter(&CLSID_VideoInputDeviceCategory, FILTER_NAME, FILTER_CLASSID);
                hr = AMovieDllRegisterServer2(FALSE);
            }
            RegOverridePredefKey(HKEY_CLASSES_ROOT, nullptr);
        }
        if (classes)
        {
            RegCloseKey(classes);
        }
        pFM2->Release();
    }
    if (SUCCEEDED(hr_init))
    {
        CoUninitialize();
    }
    return hr;
}

} // namespace

extern "C" HRESULT __stdcall AndroidWebcamRegisterUser()   { return registerForUser(true); }
extern "C" HRESULT __stdcall AndroidWebcamUnregisterUser() { return registerForUser(false); }

extern "C" BOOL WINAPI DllEntryPoint(HINSTANCE, ULONG, LPVOID);

BOOL APIENTRY DllMain(HANDLE hModule, DWORD  dwReason, LPVOID lpReserved)
{
    return DllEntryPoint((HINSTANCE)(hModule), dwReason, lpReserved);
}


//
// Softcam Sender API
//

extern "C" scCamera scCreateCamera(int width, int height, float framerate)
{
    return softcam::sender::CreateCamera(width, height, framerate);
}

extern "C" void     scDeleteCamera(scCamera camera)
{
    return softcam::sender::DeleteCamera(camera);
}

extern "C" void     scSendFrame(scCamera camera, const void* image_bits)
{
    return softcam::sender::SendFrame(camera, image_bits);
}

extern "C" bool     scWaitForConnection(scCamera camera, float timeout)
{
    return softcam::sender::WaitForConnection(camera, timeout);
}

extern "C" bool     scIsConnected(scCamera camera)
{
    return softcam::sender::IsConnected(camera);
}
