// uandroid-camera-setup.exe - installs or removes the uAndroid Camera Windows camera.
// Needs administrator rights (uAndroid Webcam starts it with one Windows prompt):
//
//   install <uandroid-camera.dll>   copy it to Program Files, register it machine-wide (the
//                                   camera service only reads HKLM), create the camera
//   uninstall                       remove the camera, unregister, delete the files
//
// Each install copies the DLL under a name of its own. The camera service keeps the one it has
// loaded (and locked) until the apps using the camera let go; a new name is picked up by the
// next app that opens the camera. Older copies are deleted, at the next restart if still loaded;
// since no name is used twice, that restart can never take a newer camera with it.
//
// The camera is created for all users with System lifetime, so it stays listed across
// reboots, like a plugged-in webcam. Writes %ProgramData%\uAndroid Camera\setup.log.

#include <windows.h>
#include <initguid.h>
#include <mfapi.h>
#include <mfidl.h>
#include <mfvirtualcamera.h>
#include <sddl.h>
#include <knownfolders.h>
#include <shlobj.h>
#include <wrl/client.h>

#include <cstdio>
#include <string>

#pragma comment(lib, "mfplat.lib")
#pragma comment(lib, "mfsensorgroup.lib")
#pragma comment(lib, "ole32.lib")
#pragma comment(lib, "shell32.lib")
#pragma comment(lib, "advapi32.lib")

using Microsoft::WRL::ComPtr;

static const wchar_t* CAMERA_NAME = L"uAndroid Camera";
static const wchar_t* CAMERA_CLSID = L"{F9AC11BC-4487-4345-80AA-7F34B834C7AC}";
static std::wstring g_log;

static std::wstring KnownFolder(REFKNOWNFOLDERID id)
{
    PWSTR path = nullptr;
    std::wstring out;
    if (SUCCEEDED(SHGetKnownFolderPath(id, 0, nullptr, &path)))
        out = path;
    CoTaskMemFree(path);
    return out;
}

static void Log(const wchar_t* fmt, ...)
{
    wchar_t line[1024];
    va_list args;
    va_start(args, fmt);
    vswprintf_s(line, fmt, args);
    va_end(args);
    FILE* f = nullptr;
    if (!g_log.empty() && _wfopen_s(&f, g_log.c_str(), L"a, ccs=UTF-8") == 0 && f)
    {
        SYSTEMTIME t;
        GetLocalTime(&t);
        fwprintf(f, L"%04u-%02u-%02u %02u:%02u:%02u  %s\n", t.wYear, t.wMonth, t.wDay, t.wHour, t.wMinute, t.wSecond, line);
        fclose(f);
    }
}

// %ProgramData%\uAndroid Camera: the log, and canvas.txt that uAndroid Webcam (a normal user) writes
static std::wstring DataDir()
{
    std::wstring dir = KnownFolder(FOLDERID_ProgramData) + L"\\uAndroid Camera";
    PSECURITY_DESCRIPTOR sd = nullptr;
    ConvertStringSecurityDescriptorToSecurityDescriptorW(
        L"D:PAI(A;OICI;FA;;;SY)(A;OICI;FA;;;BA)(A;OICI;0x1301bf;;;BU)", SDDL_REVISION_1, &sd, nullptr);
    SECURITY_ATTRIBUTES sa{sizeof(sa), sd, FALSE};
    CreateDirectoryW(dir.c_str(), &sa);
    if (sd)
        LocalFree(sd);
    return dir;
}

static HRESULT OpenCamera(IMFVirtualCamera** camera)
{
    // the same parameters open the existing camera (it is keyed off them)
    return MFCreateVirtualCamera(MFVirtualCameraType_SoftwareCameraSource, MFVirtualCameraLifetime_System,
                                 MFVirtualCameraAccess_AllUsers, CAMERA_NAME, CAMERA_CLSID, nullptr, 0, camera);
}

static HRESULT CallExport(const std::wstring& dll, const char* name)
{
    HMODULE mod = LoadLibraryExW(dll.c_str(), nullptr, LOAD_WITH_ALTERED_SEARCH_PATH);
    if (!mod)
        return HRESULT_FROM_WIN32(GetLastError());
    auto fn = reinterpret_cast<HRESULT(STDAPICALLTYPE*)()>(GetProcAddress(mod, name));
    HRESULT hr = fn ? fn() : HRESULT_FROM_WIN32(ERROR_PROC_NOT_FOUND);
    FreeLibrary(mod);
    return hr;
}

static void DeleteOrLater(const std::wstring& path)
{
    if (!DeleteFileW(path.c_str()) && GetLastError() != ERROR_FILE_NOT_FOUND)
        MoveFileExW(path.c_str(), nullptr, MOVEFILE_DELAY_UNTIL_REBOOT);     // still loaded: at restart
}

static std::wstring CameraDir() { return KnownFolder(FOLDERID_ProgramFiles) + L"\\uAndroid Camera"; }

// Every camera DLL in the folder but `keep` (a file name; empty: all of them).
static void RemoveCopies(const std::wstring& dir, const std::wstring& keep)
{
    WIN32_FIND_DATAW found;
    HANDLE h = FindFirstFileW((dir + L"\\*.dll").c_str(), &found);
    if (h == INVALID_HANDLE_VALUE)
        return;
    do
    {
        if (keep.empty() || _wcsicmp(found.cFileName, keep.c_str()) != 0)
            DeleteOrLater(dir + L"\\" + found.cFileName);
    } while (FindNextFileW(h, &found));
    FindClose(h);
}

// One early 1.3.0 build installed into "Program FilesuAndroid Camera" (a missing backslash):
// that folder and its DLL go, at the next restart while the camera service still has it loaded.
static void RemoveStrayFolder()
{
    std::wstring stray = KnownFolder(FOLDERID_ProgramFiles) + L"uAndroid Camera";
    RemoveCopies(stray, L"");
    if (!RemoveDirectoryW(stray.c_str()) && GetLastError() == ERROR_DIR_NOT_EMPTY)
        MoveFileExW(stray.c_str(), nullptr, MOVEFILE_DELAY_UNTIL_REBOOT);
}

static int Install(const std::wstring& source)
{
    std::wstring dir = CameraDir();
    CreateDirectoryW(dir.c_str(), nullptr);
    FILETIME now;
    GetSystemTimeAsFileTime(&now);
    wchar_t name[64];
    swprintf_s(name, L"uacam-%08lx%08lx.dll", now.dwHighDateTime, now.dwLowDateTime);
    std::wstring target = dir + L"\\" + name;
    if (!CopyFileW(source.c_str(), target.c_str(), TRUE))
    {
        DWORD err = GetLastError();
        Log(L"copy %s failed: %lu", source.c_str(), err);
        return HRESULT_FROM_WIN32(err);
    }
    DeleteFileW((target + L":Zone.Identifier").c_str());    // a downloaded copy would be blocked
    Log(L"copied to %s", target.c_str());

    HRESULT hr = CallExport(target, "DllRegisterServer");
    Log(L"DllRegisterServer: 0x%08lX", hr);
    if (FAILED(hr))
    {
        DeleteFileW(target.c_str());
        return hr;
    }
    RemoveCopies(dir, name);
    RemoveStrayFolder();

    ComPtr<IMFVirtualCamera> camera;
    hr = OpenCamera(&camera);
    Log(L"MFCreateVirtualCamera: 0x%08lX", hr);
    if (FAILED(hr))
        return hr;
    hr = camera->Start(nullptr);
    Log(L"Start: 0x%08lX", hr);
    return SUCCEEDED(hr) ? 0 : hr;      // released without Remove: a System camera stays
}

static int Uninstall()
{
    ComPtr<IMFVirtualCamera> camera;
    HRESULT hr = OpenCamera(&camera);
    if (SUCCEEDED(hr))
        hr = camera->Remove();
    Log(L"Remove: 0x%08lX", hr);
    LONG r = RegDeleteTreeW(HKEY_LOCAL_MACHINE, (std::wstring(L"Software\\Classes\\CLSID\\") + CAMERA_CLSID).c_str());
    Log(L"unregister: %ld", r);

    std::wstring dir = CameraDir();
    RemoveCopies(dir, L"");
    RemoveDirectoryW(dir.c_str());
    RemoveStrayFolder();
    return 0;
}

int wmain(int argc, wchar_t** argv)
{
    g_log = DataDir() + L"\\setup.log";
    if (FAILED(CoInitializeEx(nullptr, COINIT_MULTITHREADED)) || FAILED(MFStartup(MF_VERSION)))
        return 1;
    int code = 2;
    if (argc >= 3 && _wcsicmp(argv[1], L"install") == 0)
    {
        Log(L"install %s", argv[2]);
        code = Install(argv[2]);
    }
    else if (argc >= 2 && _wcsicmp(argv[1], L"uninstall") == 0)
    {
        Log(L"uninstall");
        code = Uninstall();
    }
    Log(L"exit 0x%08X", (unsigned)code);
    MFShutdown();
    CoUninitialize();
    return code;
}
