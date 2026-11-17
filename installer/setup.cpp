// setup.cpp - the uAndroid Webcam installer, updater and uninstaller (one small exe, no admin).
//
//   uAndroid-Webcam-Setup.exe              install, or update in place over an installed copy
//   uninstall.exe /uninstall               remove it (Apps & features runs this)
//   ... /quiet                             no window: defaults (both shortcuts, no launch)
//
// Installs for this Windows user in %LOCALAPPDATA%\Programs\uAndroid Webcam; profiles and
// settings live in %LOCALAPPDATA%\uAndroid Webcam, so updates and uninstalls keep them.
// A running copy is asked to quit first (its Quit event), then ended if it does not.
// The old "Android Webcam" (an unzipped folder, before the uAndroid name) is removed when
// found: its profiles and settings move over first. So is what the first name, CamCam, left.
//
// The app's files are appended to this exe by build_windows.py: one LZMS-compressed blob
// (Windows' own Compression API), then a 32-byte trailer:
//   u64 offset, u64 compressed size, u64 raw size, "UAWSETUP"
// The blob is "UAWPACK1", then per file: u32 name length, UTF-8 name ('/'), u64 size, bytes.

#include <windows.h>
#include <commctrl.h>
#include <compressapi.h>
#include <knownfolders.h>
#include <propkey.h>
#include <propvarutil.h>
#include <shellapi.h>
#include <shlobj.h>
#include <shobjidl.h>
#include <tlhelp32.h>
#include <gdiplus.h>

#include <atomic>
#include <cmath>
#include <cstdarg>
#include <cstdint>
#include <cwctype>
#include <string>
#include <vector>

#pragma comment(lib, "advapi32.lib")
#pragma comment(lib, "cabinet.lib")
#pragma comment(lib, "comctl32.lib")
#pragma comment(lib, "gdi32.lib")
#pragma comment(lib, "gdiplus.lib")
#pragma comment(lib, "ole32.lib")
#pragma comment(lib, "propsys.lib")
#pragma comment(lib, "shell32.lib")
#pragma comment(lib, "user32.lib")

#ifndef APP_VERSION
#define APP_VERSION L"dev"
#endif

static const wchar_t* APP = L"uAndroid Webcam";
static const wchar_t* EXE = L"uAndroid Webcam.exe";
static const wchar_t* UNINSTALL_KEY = L"Software\\Microsoft\\Windows\\CurrentVersion\\Uninstall\\uAndroidWebcam";
static const wchar_t* RUN_KEY = L"Software\\Microsoft\\Windows\\CurrentVersion\\Run";
static const wchar_t* RUN_NAME = L"uAndroidWebcam";
static const wchar_t* OLD_RUN_NAME = L"AndroidWebcam";
static const wchar_t* OLD_EXE = L"Android Webcam.exe";
static const wchar_t* AUMID = L"akilluminati47.uAndroidWebcam";
static const wchar_t* QUIT_EVENT = L"Local\\uAndroidWebcam.Quit";
static const wchar_t* INSTANCE_MUTEX = L"Local\\uAndroidWebcam.Instance";
static const wchar_t* DSHOW_CLSID = L"{8C9D5F64-44C6-4B6B-A72D-6924BD48A8DA}";
static const wchar_t* MF_CLSID = L"{F9AC11BC-4487-4345-80AA-7F34B834C7AC}";

// ------------------------------------------------------------------ small helpers

static std::wstring Known(REFKNOWNFOLDERID id)
{
    PWSTR p = nullptr;
    std::wstring out;
    if (SUCCEEDED(SHGetKnownFolderPath(id, KF_FLAG_CREATE, nullptr, &p)))
        out = p;
    CoTaskMemFree(p);
    return out;
}

static std::wstring InstallDir() { return Known(FOLDERID_UserProgramFiles) + L"\\" + APP; }
static std::wstring DataDir() { return Known(FOLDERID_LocalAppData) + L"\\" + APP; }
static std::wstring DesktopLink() { return Known(FOLDERID_Desktop) + L"\\" + APP + L".lnk"; }
static std::wstring StartLink() { return Known(FOLDERID_Programs) + L"\\" + APP + L".lnk"; }

static bool Exists(const std::wstring& p) { return GetFileAttributesW(p.c_str()) != INVALID_FILE_ATTRIBUTES; }

static std::wstring Lower(std::wstring s)
{
    for (auto& c : s)
        c = (wchar_t)towlower(c);
    return s;
}

static std::wstring SelfPath()
{
    wchar_t buf[MAX_PATH * 2];
    DWORD n = GetModuleFileNameW(nullptr, buf, (DWORD)std::size(buf));
    return std::wstring(buf, n);
}

static std::wstring Parent(const std::wstring& p)
{
    size_t i = p.find_last_of(L"\\/");
    return i == std::wstring::npos ? p : p.substr(0, i);
}

// Every step and its result go to %TEMP%\uAndroid Webcam setup.log
static void Log(const wchar_t* fmt, ...)
{
    wchar_t msg[2048], line[2200], tmp[MAX_PATH];
    va_list ap;
    va_start(ap, fmt);
    _vsnwprintf_s(msg, _TRUNCATE, fmt, ap);
    va_end(ap);
    SYSTEMTIME t;
    GetLocalTime(&t);
    _snwprintf_s(line, _TRUNCATE, L"%04d-%02d-%02d %02d:%02d:%02d.%03d  %s\r\n", t.wYear, t.wMonth, t.wDay, t.wHour,
                 t.wMinute, t.wSecond, t.wMilliseconds, msg);
    GetTempPathW(MAX_PATH, tmp);
    std::wstring path = std::wstring(tmp) + L"uAndroid Webcam setup.log";
    HANDLE f = CreateFileW(path.c_str(), FILE_APPEND_DATA, FILE_SHARE_READ, nullptr, OPEN_ALWAYS,
                           FILE_ATTRIBUTE_NORMAL, nullptr);
    if (f == INVALID_HANDLE_VALUE)
        return;
    char utf8[6600];
    int n = WideCharToMultiByte(CP_UTF8, 0, line, -1, utf8, (int)sizeof(utf8), nullptr, nullptr);
    DWORD wrote = 0;
    if (n > 1)
        WriteFile(f, utf8, (DWORD)(n - 1), &wrote, nullptr);
    CloseHandle(f);
}

static void MakeDirs(const std::wstring& dir)
{
    SHCreateDirectoryExW(nullptr, dir.c_str(), nullptr);
}

// Deletes a folder and everything in it; files in use are left (they go at the next update).
static void DeleteTree(const std::wstring& dir)
{
    WIN32_FIND_DATAW f;
    HANDLE h = FindFirstFileW((dir + L"\\*").c_str(), &f);
    if (h != INVALID_HANDLE_VALUE)
    {
        do
        {
            std::wstring name = f.cFileName;
            if (name == L"." || name == L"..")
                continue;
            std::wstring path = dir + L"\\" + name;
            if (f.dwFileAttributes & FILE_ATTRIBUTE_DIRECTORY)
                DeleteTree(path);
            else
            {
                SetFileAttributesW(path.c_str(), FILE_ATTRIBUTE_NORMAL);
                DeleteFileW(path.c_str());
            }
        } while (FindNextFileW(h, &f));
        FindClose(h);
    }
    RemoveDirectoryW(dir.c_str());
}

static std::wstring RegString(HKEY root, const wchar_t* key, const wchar_t* name)
{
    wchar_t buf[2048];
    DWORD size = sizeof(buf);
    if (RegGetValueW(root, key, name, RRF_RT_REG_SZ, nullptr, buf, &size) != ERROR_SUCCESS)
        return L"";
    return buf;
}

static LSTATUS DeleteRunValue(const wchar_t* name)
{
    HKEY k;
    LSTATUS s = RegOpenKeyExW(HKEY_CURRENT_USER, RUN_KEY, 0, KEY_SET_VALUE, &k);
    if (s == ERROR_SUCCESS)
    {
        s = RegDeleteValueW(k, name);
        RegCloseKey(k);
    }
    return s;
}

// The exe path inside a Run value or command line like "C:\x\app.exe" -flag
static std::wstring ExeOf(const std::wstring& cmd)
{
    if (!cmd.empty() && cmd[0] == L'"')
    {
        size_t end = cmd.find(L'"', 1);
        return end == std::wstring::npos ? L"" : cmd.substr(1, end - 1);
    }
    size_t sp = Lower(cmd).find(L".exe");
    return sp == std::wstring::npos ? cmd : cmd.substr(0, sp + 4);
}

// ------------------------------------------------------------------ running copies

// Full image paths of running processes that match
template <typename F> static void ForEachProcess(F&& visit)
{
    HANDLE snap = CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0);
    if (snap == INVALID_HANDLE_VALUE)
        return;
    PROCESSENTRY32W pe{sizeof(pe)};
    for (BOOL ok = Process32FirstW(snap, &pe); ok; ok = Process32NextW(snap, &pe))
    {
        if (pe.th32ProcessID == GetCurrentProcessId())
            continue;
        HANDLE p = OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION | PROCESS_TERMINATE | SYNCHRONIZE, FALSE,
                               pe.th32ProcessID);
        if (!p)
            continue;
        wchar_t buf[MAX_PATH * 2];
        DWORD n = (DWORD)std::size(buf);
        if (QueryFullProcessImageNameW(p, 0, buf, &n))
            visit(p, std::wstring(buf, n));
        CloseHandle(p);
    }
    CloseHandle(snap);
}

static void EndProcessesIn(const std::wstring& dir)
{
    std::wstring prefix = Lower(dir) + L"\\";
    ForEachProcess([&](HANDLE p, const std::wstring& path) {
        if (Lower(path).rfind(prefix, 0) == 0)
        {
            TerminateProcess(p, 0);
            WaitForSingleObject(p, 3000);
        }
    });
}

// Ask a running uAndroid Webcam to quit (it saves its settings), wait, then end what is left.
static void CloseRunning(const std::wstring& dir)
{
    HANDLE ev = OpenEventW(EVENT_MODIFY_STATE, FALSE, QUIT_EVENT);
    if (ev)
    {
        SetEvent(ev);
        CloseHandle(ev);
    }
    for (int i = 0; i < 80; i++)        // up to 8 s
    {
        HANDLE m = OpenMutexW(SYNCHRONIZE, FALSE, INSTANCE_MUTEX);
        if (!m)
            break;
        CloseHandle(m);
        Sleep(100);
    }
    EndProcessesIn(dir);
}

// ------------------------------------------------------------------ the old "Android Webcam"

// Folders of the old unzipped app: from its Start-with-Windows entry, and from running copies.
static std::vector<std::wstring> FindOldCopies()
{
    std::vector<std::wstring> dirs;
    auto add = [&](const std::wstring& exe) {
        if (exe.empty() || Lower(exe.substr(exe.find_last_of(L"\\/") + 1)) != Lower(OLD_EXE) || !Exists(exe))
            return;
        std::wstring d = Parent(exe);
        for (auto& x : dirs)
            if (Lower(x) == Lower(d))
                return;
        dirs.push_back(d);
    };
    add(ExeOf(RegString(HKEY_CURRENT_USER, RUN_KEY, OLD_RUN_NAME)));
    ForEachProcess([&](HANDLE, const std::wstring& path) { add(path); });
    return dirs;
}

// Moves its profiles and settings over, then deletes only the files the old app shipped.
static void RemoveOldCopy(const std::wstring& dir, const std::wstring& data)
{
    std::wstring exe = Lower(dir + L"\\" + OLD_EXE);
    ForEachProcess([&](HANDLE p, const std::wstring& path) {
        if (Lower(path) == exe)
        {
            TerminateProcess(p, 0);
            WaitForSingleObject(p, 3000);
        }
    });
    for (const wchar_t* f : {L"profiles.json", L"settings.json", L"capabilities.json"})
    {
        std::wstring from = dir + L"\\" + f, to = data + L"\\" + f;
        if (Exists(from) && !Exists(to))
            CopyFileW(from.c_str(), to.c_str(), TRUE);
    }
    for (const wchar_t* f : {OLD_EXE, L"LICENSE", L"LICENSE-softcam", L"LICENSE-VCamSample", L"profiles.json",
                             L"settings.json", L"capabilities.json", L"profiles.json.bak", L"settings.json.bak",
                             L"capabilities.json.bak"})
        DeleteFileW((dir + L"\\" + f).c_str());
    DeleteTree(dir + L"\\_internal");
    RemoveDirectoryW(dir.c_str());      // only when nothing else is in it
}

// A camera DLL that some app (a browser, Discord) loaded while listing cameras cannot be deleted
// until that app restarts, but it can be moved: into Temp, so its folder can go now.
static void DeleteOrMoveAway(const std::wstring& path)
{
    SetFileAttributesW(path.c_str(), FILE_ATTRIBUTE_NORMAL);
    if (DeleteFileW(path.c_str()) || GetLastError() == ERROR_FILE_NOT_FOUND)
        return;
    wchar_t tmp[MAX_PATH];
    GetTempPathW(MAX_PATH, tmp);
    std::wstring to = std::wstring(tmp) + L"uAndroid-old-" + std::to_wstring(GetTickCount64()) + L"-" +
                      path.substr(path.find_last_of(L"\\") + 1);
    MoveFileExW(path.c_str(), to.c_str(), MOVEFILE_REPLACE_EXISTING);
}

static std::wstring OldCamCamDir() { return Known(FOLDERID_LocalAppData) + L"\\CamCam"; }
static std::wstring OldDataDir() { return Known(FOLDERID_LocalAppData) + L"\\AndroidWebcam"; }

static bool HasOldLeftovers()
{
    HKEY k;
    bool key = RegOpenKeyExW(HKEY_CURRENT_USER, L"Software\\CamCam", 0, KEY_READ, &k) == ERROR_SUCCESS;
    if (key)
        RegCloseKey(k);
    return key || Exists(OldCamCamDir()) || Exists(OldDataDir()) ||
           !RegString(HKEY_CURRENT_USER, RUN_KEY, L"CamCam").empty();
}

// CamCam (the first name) and the data folder of Android Webcam (the second): their camera
// copies, settings and start entries go; a downloaded adb moves to the new data folder.
static void RemoveOldLeftovers(const std::wstring& data)
{
    DeleteRunValue(OLD_RUN_NAME);
    DeleteRunValue(L"CamCam");
    RegDeleteTreeW(HKEY_CURRENT_USER, L"Software\\CamCam");
    RegDeleteTreeW(HKEY_CURRENT_USER,
                   L"Software\\Classes\\CLSID\\{860BB310-5D01-11d0-BD3B-00A0C911CE86}\\Instance\\CamCam");
    // the OBS-only camera may still be registered from one of these folders: that copy stays
    std::wstring registered = Lower(RegString(HKEY_CURRENT_USER, (std::wstring(L"Software\\Classes\\CLSID\\") +
                                              DSHOW_CLSID + L"\\InprocServer32").c_str(), L""));
    for (const std::wstring& dir : {OldCamCamDir(), OldDataDir()})
    {
        if (!Exists(dir))
            continue;
        std::wstring tools = dir + L"\\platform-tools";
        if (Exists(tools) && !Exists(data + L"\\platform-tools"))
            MoveFileExW(tools.c_str(), (data + L"\\platform-tools").c_str(), 0);
        bool keep = false;
        WIN32_FIND_DATAW f;
        HANDLE h = FindFirstFileW((dir + L"\\*.dll").c_str(), &f);
        if (h != INVALID_HANDLE_VALUE)
        {
            do
            {
                std::wstring path = dir + L"\\" + f.cFileName;
                if (Lower(path) == registered)
                    keep = true;
                else
                    DeleteOrMoveAway(path);
            } while (FindNextFileW(h, &f));
            FindClose(h);
        }
        if (!keep && !Exists(tools))       // an adb still running from there keeps its folder
            DeleteTree(dir);
    }
}

// ------------------------------------------------------------------ the payload

static bool ReadPayload(std::vector<BYTE>& raw, std::wstring& err)
{
    HANDLE f = CreateFileW(SelfPath().c_str(), GENERIC_READ, FILE_SHARE_READ, nullptr, OPEN_EXISTING, 0, nullptr);
    if (f == INVALID_HANDLE_VALUE)
    {
        err = L"cannot read the installer";
        return false;
    }
    LARGE_INTEGER size{};
    GetFileSizeEx(f, &size);
    struct { uint64_t offset, packed, raw; char magic[8]; } t{};
    LARGE_INTEGER at;
    at.QuadPart = size.QuadPart - (LONGLONG)sizeof(t);
    DWORD got = 0;
    bool ok = size.QuadPart > (LONGLONG)sizeof(t) && SetFilePointerEx(f, at, nullptr, FILE_BEGIN) &&
              ReadFile(f, &t, sizeof(t), &got, nullptr) && got == sizeof(t) &&
              memcmp(t.magic, "UAWSETUP", 8) == 0 && t.offset + t.packed + sizeof(t) == (uint64_t)size.QuadPart;
    std::vector<BYTE> packed;
    if (ok)
    {
        packed.resize((size_t)t.packed);
        at.QuadPart = (LONGLONG)t.offset;
        ok = SetFilePointerEx(f, at, nullptr, FILE_BEGIN) &&
             ReadFile(f, packed.data(), (DWORD)packed.size(), &got, nullptr) && got == packed.size();
    }
    CloseHandle(f);
    if (!ok)
    {
        err = L"this copy has no app inside (damaged download?)";
        return false;
    }
    DECOMPRESSOR_HANDLE d = nullptr;
    raw.resize((size_t)t.raw);
    SIZE_T out = 0;
    ok = CreateDecompressor(COMPRESS_ALGORITHM_LZMS, nullptr, &d) &&
         Decompress(d, packed.data(), packed.size(), raw.data(), raw.size(), &out) && out == raw.size();
    if (d)
        CloseDecompressor(d);
    if (!ok || raw.size() < 8 || memcmp(raw.data(), "UAWPACK1", 8) != 0)
    {
        err = L"the app inside the installer is damaged";
        return false;
    }
    return true;
}

// The installer exe without its payload: what goes in as uninstall.exe.
static bool WriteUninstaller(const std::wstring& to)
{
    std::wstring self = SelfPath();
    HANDLE f = CreateFileW(self.c_str(), GENERIC_READ, FILE_SHARE_READ, nullptr, OPEN_EXISTING, 0, nullptr);
    if (f == INVALID_HANDLE_VALUE)
        return false;
    LARGE_INTEGER size{};
    GetFileSizeEx(f, &size);
    struct { uint64_t offset, packed, raw; char magic[8]; } t{};
    LARGE_INTEGER at;
    at.QuadPart = size.QuadPart - (LONGLONG)sizeof(t);
    DWORD got = 0;
    uint64_t stub = (uint64_t)size.QuadPart;
    if (SetFilePointerEx(f, at, nullptr, FILE_BEGIN) && ReadFile(f, &t, sizeof(t), &got, nullptr) &&
        got == sizeof(t) && memcmp(t.magic, "UAWSETUP", 8) == 0)
        stub = t.offset;
    std::vector<BYTE> bytes((size_t)stub);
    at.QuadPart = 0;
    bool ok = SetFilePointerEx(f, at, nullptr, FILE_BEGIN) &&
              ReadFile(f, bytes.data(), (DWORD)bytes.size(), &got, nullptr) && got == bytes.size();
    CloseHandle(f);
    if (!ok)
        return false;
    HANDLE o = CreateFileW(to.c_str(), GENERIC_WRITE, 0, nullptr, CREATE_ALWAYS, 0, nullptr);
    if (o == INVALID_HANDLE_VALUE)
        return false;
    ok = WriteFile(o, bytes.data(), (DWORD)bytes.size(), &got, nullptr) && got == bytes.size();
    CloseHandle(o);
    return ok;
}

// ------------------------------------------------------------------ shortcuts and registry

static void Shortcut(const std::wstring& link, bool want)
{
    if (!want)
    {
        DeleteFileW(link.c_str());
        return;
    }
    std::wstring dir = InstallDir(), exe = dir + L"\\" + EXE;
    IShellLinkW* sl = nullptr;
    if (FAILED(CoCreateInstance(CLSID_ShellLink, nullptr, CLSCTX_INPROC_SERVER, IID_PPV_ARGS(&sl))))
        return;
    sl->SetPath(exe.c_str());
    sl->SetWorkingDirectory(dir.c_str());
    sl->SetIconLocation(exe.c_str(), 0);
    sl->SetDescription(L"Your Android phone as a webcam");
    IPropertyStore* ps = nullptr;
    if (SUCCEEDED(sl->QueryInterface(IID_PPV_ARGS(&ps))))
    {
        PROPVARIANT pv;
        if (SUCCEEDED(InitPropVariantFromString(AUMID, &pv)))     // same taskbar button as the app
        {
            ps->SetValue(PKEY_AppUserModel_ID, pv);
            ps->Commit();
            PropVariantClear(&pv);
        }
        ps->Release();
    }
    MakeDirs(Parent(link));     // the Start menu folder may not exist yet on a fresh profile
    IPersistFile* pf = nullptr;
    if (SUCCEEDED(sl->QueryInterface(IID_PPV_ARGS(&pf))))
    {
        pf->Save(link.c_str(), TRUE);
        pf->Release();
    }
    sl->Release();
}

static void SetString(HKEY k, const wchar_t* name, const std::wstring& v)
{
    RegSetValueExW(k, name, 0, REG_SZ, (const BYTE*)v.c_str(), (DWORD)((v.size() + 1) * sizeof(wchar_t)));
}

static void SetDword(HKEY k, const wchar_t* name, DWORD v)
{
    RegSetValueExW(k, name, 0, REG_DWORD, (const BYTE*)&v, sizeof(v));
}

static void RegisterUninstall(const std::wstring& dir, DWORD kb)
{
    HKEY k;
    if (RegCreateKeyExW(HKEY_CURRENT_USER, UNINSTALL_KEY, 0, nullptr, 0, KEY_SET_VALUE, nullptr, &k, nullptr))
        return;
    std::wstring un = L"\"" + dir + L"\\uninstall.exe\" /uninstall";
    SetString(k, L"DisplayName", APP);
    SetString(k, L"DisplayVersion", APP_VERSION);
    SetString(k, L"Publisher", L"akilluminati47");
    SetString(k, L"DisplayIcon", dir + L"\\" + EXE + L",0");
    SetString(k, L"InstallLocation", dir);
    SetString(k, L"UninstallString", un);
    SetString(k, L"QuietUninstallString", un + L" /quiet");
    SetString(k, L"URLInfoAbout", L"https://uandroid-webcam.pages.dev/");
    SetDword(k, L"NoModify", 1);
    SetDword(k, L"NoRepair", 1);
    SetDword(k, L"EstimatedSize", kb);
    RegCloseKey(k);
}

// ------------------------------------------------------------------ install / uninstall work

struct Progress
{
    std::atomic<int> percent{0};
    CRITICAL_SECTION lock;
    std::wstring text;
    HWND notify = nullptr;
    Progress() { InitializeCriticalSection(&lock); }
    void Say(const std::wstring& s, int pct = -1)
    {
        EnterCriticalSection(&lock);
        text = s;
        LeaveCriticalSection(&lock);
        if (pct >= 0)
            percent = pct;
        if (notify)
            PostMessageW(notify, WM_APP + 1, 0, 0);
    }
    std::wstring Text()
    {
        EnterCriticalSection(&lock);
        std::wstring s = text;
        LeaveCriticalSection(&lock);
        return s;
    }
};

static Progress g_progress;

// Returns an empty string on success, else what went wrong.
static std::wstring DoInstall()
{
    std::wstring dir = InstallDir(), data = DataDir();
    Log(L"--- install %s to %s", APP_VERSION, dir.c_str());
    MakeDirs(dir);
    MakeDirs(data);
    g_progress.Say(L"Closing uAndroid Webcam...", 2);
    CloseRunning(dir);
    g_progress.Say(L"Preparing...", 4);
    for (auto& old : FindOldCopies())       // older names go quietly
    {
        Log(L"removing an old copy: %s", old.c_str());
        RemoveOldCopy(old, data);
    }
    if (HasOldLeftovers())
    {
        Log(L"removing leftovers of older names");
        RemoveOldLeftovers(data);
    }
    else
        DeleteRunValue(OLD_RUN_NAME);

    g_progress.Say(L"Unpacking...", 6);
    std::vector<BYTE> raw;
    std::wstring err;
    if (!ReadPayload(raw, err))
        return err;
    DeleteTree(dir + L"\\_internal");       // no files from an older version linger
    MakeDirs(dir);

    size_t at = 8, total = raw.size();
    while (at < total)
    {
        if (at + 4 > total)
            return L"the app inside the installer is damaged";
        uint32_t n;
        memcpy(&n, raw.data() + at, 4);
        at += 4;
        if (at + n + 8 > total)
            return L"the app inside the installer is damaged";
        int wn = MultiByteToWideChar(CP_UTF8, 0, (const char*)raw.data() + at, (int)n, nullptr, 0);
        std::wstring name(wn, L'\0');
        MultiByteToWideChar(CP_UTF8, 0, (const char*)raw.data() + at, (int)n, name.data(), wn);
        at += n;
        uint64_t size;
        memcpy(&size, raw.data() + at, 8);
        at += 8;
        if (at + size > total || name.find(L"..") != std::wstring::npos || name.empty() || name[0] == L'/')
            return L"the app inside the installer is damaged";
        for (auto& c : name)
            if (c == L'/')
                c = L'\\';
        std::wstring path = dir + L"\\" + name;
        MakeDirs(Parent(path));
        HANDLE f = CreateFileW(path.c_str(), GENERIC_WRITE, 0, nullptr, CREATE_ALWAYS, FILE_ATTRIBUTE_NORMAL, nullptr);
        if (f == INVALID_HANDLE_VALUE)
            return L"could not write " + name + L" (in use?)";
        DWORD wrote = 0;
        BOOL ok = size == 0 || WriteFile(f, raw.data() + at, (DWORD)size, &wrote, nullptr);
        CloseHandle(f);
        if (!ok || wrote != size)
            return L"could not write " + name + L" (disk full?)";
        at += (size_t)size;
        g_progress.Say(L"Installing...", 8 + (int)(88.0 * at / total));
    }
    if (!WriteUninstaller(dir + L"\\uninstall.exe"))
        return L"could not write uninstall.exe";
    RegisterUninstall(dir, (DWORD)(total / 1024));
    Log(L"files written, Apps entry there: %d", (int)!RegString(HKEY_CURRENT_USER, UNINSTALL_KEY,
                                                                L"DisplayVersion").empty());
    g_progress.Say(L"Done.", 100);
    Shortcut(DesktopLink(), true);
    Shortcut(StartLink(), true);
    SHChangeNotify(SHCNE_CREATE, SHCNF_PATHW, StartLink().c_str(), nullptr);
    SHChangeNotify(SHCNE_CREATE, SHCNF_PATHW, DesktopLink().c_str(), nullptr);
    SHChangeNotify(SHCNE_ASSOCCHANGED, SHCNF_IDLIST, nullptr, nullptr);
    return L"";
}

static bool g_removeData = false;
static std::wstring g_uninstallNote;

static bool KeyExists(HKEY root, const wchar_t* key)
{
    HKEY k;
    if (RegOpenKeyExW(root, key, 0, KEY_READ, &k) != ERROR_SUCCESS)
        return false;
    RegCloseKey(k);
    return true;
}

static void LogDelete(const wchar_t* what, const std::wstring& path)
{
    if (!Exists(path))
    {
        Log(L"%s: none", what);
        return;
    }
    BOOL ok = DeleteFileW(path.c_str());
    DWORD err = ok ? 0 : GetLastError();
    Log(L"%s: delete %s -> %s (%lu)", what, path.c_str(), ok ? L"ok" : L"FAILED", err);
}

// The Apps entry and the start-with-Windows entry. Run first and again at the end, so they
// go whatever happens to the files in between.
static void RemoveEntries(const std::wstring& dir)
{
    LSTATUS s = RegDeleteTreeW(HKEY_CURRENT_USER, UNINSTALL_KEY);
    Log(L"Apps entry: delete -> %ld, still there: %d", s, (int)KeyExists(HKEY_CURRENT_USER, UNINSTALL_KEY));

    std::wstring run = RegString(HKEY_CURRENT_USER, RUN_KEY, RUN_NAME);
    std::wstring exe = Lower(ExeOf(run));
    bool gone = run.empty();
    if (gone)
        Log(L"startup entry: none");
    else if (exe.rfind(Lower(dir) + L"\\", 0) == 0 || !Exists(exe))
    {
        s = DeleteRunValue(RUN_NAME);
        gone = RegString(HKEY_CURRENT_USER, RUN_KEY, RUN_NAME).empty();
        Log(L"startup entry (%s): delete -> %ld, still there: %d", run.c_str(), s, (int)!gone);
    }
    else
        Log(L"startup entry kept, it starts another copy: %s", run.c_str());
    if (gone)       // the on/off switch Task Manager and Settings > Startup keep for it
    {
        HKEY k;
        if (RegOpenKeyExW(HKEY_CURRENT_USER,
                          L"Software\\Microsoft\\Windows\\CurrentVersion\\Explorer\\StartupApproved\\Run", 0,
                          KEY_SET_VALUE, &k) == ERROR_SUCCESS)
        {
            s = RegDeleteValueW(k, RUN_NAME);
            RegCloseKey(k);
            Log(L"startup switch: delete -> %ld", s);
        }
    }
}

static std::wstring DoUninstall()
{
    std::wstring dir = InstallDir(), data = DataDir();
    Log(L"--- uninstall (setup %s) from %s, delete profiles: %d", APP_VERSION, dir.c_str(), (int)g_removeData);
    g_progress.Say(L"Closing uAndroid Webcam...", 5);
    CloseRunning(dir);
    Log(L"app closed");
    RemoveEntries(dir);
    LogDelete(L"Desktop shortcut", DesktopLink());
    LogDelete(L"Start menu entry", StartLink());

    g_progress.Say(L"Removing the cameras...", 20);
    // the OBS-only camera: registered for this user, from a copy in the data folder
    std::wstring dshow = RegString(HKEY_CURRENT_USER, (std::wstring(L"Software\\Classes\\CLSID\\") + DSHOW_CLSID +
                                                       L"\\InprocServer32").c_str(), L"");
    if (dshow.empty() || !Exists(dshow))
        Log(L"OBS-only camera: not registered");
    else
    {
        HRESULT hr = E_FAIL;
        HMODULE m = LoadLibraryExW(dshow.c_str(), nullptr, LOAD_WITH_ALTERED_SEARCH_PATH);
        if (m)
        {
            auto fn = reinterpret_cast<HRESULT(__stdcall*)()>(GetProcAddress(m, "AndroidWebcamUnregisterUser"));
            if (fn)
                hr = fn();
            FreeLibrary(m);
        }
        Log(L"OBS-only camera (%s): unregister -> 0x%08lX", dshow.c_str(), (unsigned long)hr);
    }
    // the Windows camera is machine-wide: removing it takes one administrator prompt
    std::wstring mfKey = std::wstring(L"Software\\Classes\\CLSID\\") + MF_CLSID + L"\\InprocServer32";
    std::wstring camSetup = dir + L"\\_internal\\prebuilt\\uandroid-camera-setup.exe";
    bool mf = !RegString(HKEY_LOCAL_MACHINE, mfKey.c_str(), L"").empty();
    if (!mf)
        Log(L"Windows camera: not installed");
    else if (!Exists(camSetup))
    {
        Log(L"Windows camera: installed, but its setup is missing (%s)", camSetup.c_str());
        g_uninstallNote = L"The Windows camera stays (its remover was not found).";
    }
    else
    {
        SHELLEXECUTEINFOW sei{sizeof(sei)};
        sei.fMask = SEE_MASK_NOCLOSEPROCESS;
        sei.lpVerb = L"runas";
        sei.lpFile = camSetup.c_str();
        sei.lpParameters = L"uninstall";
        sei.nShow = SW_HIDE;
        if (ShellExecuteExW(&sei) && sei.hProcess)
        {
            DWORD wait = WaitForSingleObject(sei.hProcess, 60000), code = 0;
            GetExitCodeProcess(sei.hProcess, &code);
            CloseHandle(sei.hProcess);
            bool left = !RegString(HKEY_LOCAL_MACHINE, mfKey.c_str(), L"").empty();
            Log(L"Windows camera: remover wait %lu, exit %lu, still there: %d", wait, code, (int)left);
            if (left)
                g_uninstallNote = L"The Windows camera could not be removed.";
        }
        else
        {
            Log(L"Windows camera: administrator prompt refused (%lu)", GetLastError());
            g_uninstallNote = L"The Windows camera stays (its removal needs the administrator prompt).";
        }
    }

    g_progress.Say(L"Removing files...", 50);
    for (int i = 0; i < 6 && Exists(dir); i++)
    {
        if (i)
        {
            Sleep(500);
            EndProcessesIn(dir);
        }
        DeleteTree(dir);
    }
    bool left = Exists(dir);
    Log(L"app folder %s: %s", dir.c_str(), left ? L"FILES LEFT (in use)" : L"removed");
    if (left)
    {
        if (!g_uninstallNote.empty())
            g_uninstallNote += L"\n\n";
        g_uninstallNote += L"Some files were in use and stay in " + dir + L". Delete that folder later.";
    }
    RemoveEntries(dir);
    if (g_removeData)
    {
        DeleteTree(data);
        Log(L"profiles and settings %s: %s", data.c_str(), Exists(data) ? L"FILES LEFT" : L"removed");
    }
    else
    {
        // keep profiles and settings; the camera copy and adb are the app's, not the user's
        WIN32_FIND_DATAW f;
        HANDLE h = FindFirstFileW((data + L"\\android-webcam-camera*.dll").c_str(), &f);
        if (h != INVALID_HANDLE_VALUE)
        {
            do
                LogDelete(L"camera copy", data + L"\\" + f.cFileName);
            while (FindNextFileW(h, &f));
            FindClose(h);
        }
        DeleteTree(data + L"\\platform-tools");
        Log(L"profiles and settings kept in %s", data.c_str());
    }
    g_progress.Say(L"Done.", 100);
    return L"";
}

// ------------------------------------------------------------------ the window

enum Page { Welcome, Working, Finished, Failed, AskRemove, Removed };
enum State { NotInstalled, Older, UpToDate, Newer, NoVersion };

static HINSTANCE g_inst;
static HWND g_wnd, g_icon, g_title, g_state, g_text, g_check[3], g_bar, g_status, g_ok, g_extra, g_cancel;
static HFONT g_font, g_big;
static UINT g_dpi = 96;
static Page g_page;
static State g_installed;
static std::wstring g_installedVersion;
static bool g_uninstall, g_update, g_busy;
static bool g_preview;          // /preview=<page>: shows a page, every button just closes
static Page g_first = Welcome;
static std::wstring g_error;
static ULONGLONG g_animStart;
static const int ID_EXTRA = 200, WIDTH = 540, HEIGHT = 430, ANIM_MS = 700;

static int S(int v) { return MulDiv(v, (int)g_dpi, 96); }

// -1, 0, 1 for dotted versions like 1.1 and 1.10.2
static int CompareVersions(const std::wstring& a, const std::wstring& b)
{
    size_t i = 0, j = 0;
    while (i < a.size() || j < b.size())
    {
        unsigned long x = 0, y = 0;
        for (; i < a.size() && a[i] != L'.'; i++)
            if (iswdigit(a[i]))
                x = x * 10 + (a[i] - L'0');
        for (; j < b.size() && b[j] != L'.'; j++)
            if (iswdigit(b[j]))
                y = y * 10 + (b[j] - L'0');
        i++;
        j++;
        if (x != y)
            return x < y ? -1 : 1;
    }
    return 0;
}

// What is installed now. An Apps entry whose folder is gone counts as not installed.
static void ReadInstalled()
{
    g_update = Exists(InstallDir() + L"\\" + EXE);
    g_installedVersion = g_update ? RegString(HKEY_CURRENT_USER, UNINSTALL_KEY, L"DisplayVersion") : L"";
    if (!g_update)
        g_installed = NotInstalled;
    else if (g_installedVersion.empty())
        g_installed = NoVersion;
    else
    {
        int c = CompareVersions(g_installedVersion, APP_VERSION);
        g_installed = c < 0 ? Older : c > 0 ? Newer : UpToDate;
    }
}

// The green check: the circle sweeps round, then the tick draws (t 0..1; 1 = the still picture).
static void DrawCheck(HDC dc, int x, int y, int size, double t)
{
    using namespace Gdiplus;
    auto ease = [](double v) {
        v = v < 0 ? 0 : v > 1 ? 1 : v;
        return 1 - pow(1 - v, 3);
    };
    Bitmap bmp(size, size, PixelFormat32bppPARGB);
    Graphics g(&bmp);
    g.SetSmoothingMode(SmoothingModeAntiAlias);
    COLORREF bg = GetSysColor(COLOR_WINDOW);
    g.Clear(Color(255, GetRValue(bg), GetGValue(bg), GetBValue(bg)));
    REAL w = size / 12.0f < 1.6f ? 1.6f : size / 12.0f;
    Pen pen(Color(255, 0x2E, 0xA0, 0x43), w);
    pen.SetStartCap(LineCapRound);
    pen.SetEndCap(LineCapRound);
    pen.SetLineJoin(LineJoinRound);
    double ring = ease(t / 0.6), tick = ease((t - 0.45) / 0.55);
    REAL m = w / 2 + 1;
    if (ring > 0)
        g.DrawArc(&pen, m, m, size - 2 * m, size - 2 * m, -90.0f, (REAL)(360 * ring));
    if (tick > 0)
    {
        PointF a(size * 0.29f, size * 0.52f), b(size * 0.44f, size * 0.67f), c(size * 0.72f, size * 0.36f);
        double l1 = hypot(b.X - a.X, b.Y - a.Y), l2 = hypot(c.X - b.X, c.Y - b.Y), d = tick * (l1 + l2);
        if (d <= l1)
        {
            REAL k = (REAL)(d / l1);
            g.DrawLine(&pen, a, PointF(a.X + (b.X - a.X) * k, a.Y + (b.Y - a.Y) * k));
        }
        else
        {
            REAL k = (REAL)((d - l1) / l2);
            PointF pts[3] = {a, b, PointF(b.X + (c.X - b.X) * k, b.Y + (c.Y - b.Y) * k)};
            g.DrawLines(&pen, pts, 3);
        }
    }
    Graphics out(dc);
    out.DrawImage(&bmp, x, y, size, size);
}

static HWND Make(const wchar_t* cls, const wchar_t* text, DWORD style, int x, int y, int w, int h, int id = 0)
{
    HWND c = CreateWindowExW(0, cls, text, WS_CHILD | WS_CLIPSIBLINGS | style, S(x), S(y), S(w), S(h), g_wnd,
                             (HMENU)(INT_PTR)id, g_inst, nullptr);
    SendMessageW(c, WM_SETFONT, (WPARAM)g_font, TRUE);
    return c;
}

static void Show(HWND c, bool on) { ShowWindow(c, on ? SW_SHOW : SW_HIDE); }
static void Place(HWND c, int x, int y, int w, int h) { MoveWindow(c, S(x), S(y), S(w), S(h), TRUE); }
static void SetCheck(HWND c, bool on) { SendMessageW(c, BM_SETCHECK, on ? BST_CHECKED : BST_UNCHECKED, 0); }
static bool Checked(HWND c) { return SendMessageW(c, BM_GETCHECK, 0, 0) == BST_CHECKED; }

static void GoTo(Page p)
{
    g_page = p;
    bool upToDate = p == Welcome && g_installed == UpToDate;
    bool done = p == Finished || p == Removed;
    bool cancel = p == Welcome || p == AskRemove;
    for (HWND c : g_check)
        Show(c, false);
    Show(g_bar, p == Working);
    Show(g_status, p == Working);
    Show(g_state, p == Welcome);
    Show(g_icon, !done);            // the check takes the icon's place
    Show(g_extra, upToDate);
    Show(g_cancel, cancel);
    Show(g_ok, p != Working);
    Place(g_ok, cancel ? 320 : 424, HEIGHT - 48, 96, 30);
    SetWindowTextW(g_cancel, upToDate ? L"Close" : L"Cancel");
    std::wstring text, state, v = APP_VERSION;
    int top = 72, height = 200;
    switch (p)
    {
    case Welcome:
        SetWindowTextW(g_title, upToDate ? (L"uAndroid Webcam " + v).c_str()
                                : g_update ? L"Update uAndroid Webcam" : L"Install uAndroid Webcam");
        switch (g_installed)
        {
        case NotInstalled:
            state = L"Not installed yet. This installs version " + v + L".";
            break;
        case Older:
            state = L"Version " + g_installedVersion + L" is installed. This updates it to " + v +
                    L" in place; profiles stay.";
            break;
        case UpToDate:
            state = v + L" is installed and up to date.";
            break;
        case Newer:
            state = L"A newer version (" + g_installedVersion + L") is installed. This puts " + v + L" back.";
            break;
        case NoVersion:
            state = L"Installed. This updates it to " + v + L" in place; profiles stay.";
            break;
        }
        SetWindowTextW(g_state, state.c_str());
        Place(g_state, upToDate ? 112 : 88, 70, upToDate ? 406 : 430, 36);
        text = L"1. Phone: Settings > About phone > tap Build number 7 times. Then Developer options > "
               L"USB debugging on. Plug it in, tap Allow.\n\n"
               L"2. uAndroid Webcam: MENU > INSTALL PHONE APP puts the phone app (.apk) on the phone over USB.\n\n"
               L"3. MENU > INSTALL CAMERA (one Windows prompt).\n\n"
               L"4. Pick uAndroid Camera in Discord, OBS or any app.\n\n"
               L"Listed in Windows Settings > Apps like any app; uninstall there. To update, run a newer "
               L"setup: it updates in place, profiles stay.";
        SetWindowTextW(g_ok, upToDate ? L"Open" : g_installed == Older || g_installed == NoVersion ? L"Update"
                                                                                                : L"Install");
        top = 114;
        height = 256;
        break;
    case Working:
        text = g_uninstall ? L"Removing uAndroid Webcam." : L"Installing uAndroid Webcam.";
        height = 80;
        break;
    case Finished:
        SetWindowTextW(g_title, (g_installed == Older || g_installed == NoVersion
                                     ? L"uAndroid Webcam was updated to " + v
                                     : L"uAndroid Webcam " + v + L" is installed").c_str());
        text = L"Next: MENU > INSTALL PHONE APP, then MENU > INSTALL CAMERA.\n\nPick what to add, then Finish.";
        SetWindowTextW(g_check[0], L"Desktop shortcut");
        SetWindowTextW(g_check[1], L"Start menu entry");
        SetWindowTextW(g_check[2], L"Open uAndroid Webcam now");
        for (HWND c : g_check)
        {
            SetCheck(c, true);
            Show(c, true);
        }
        SetWindowTextW(g_ok, L"Finish");
        height = 62;
        break;
    case Failed:
        SetWindowTextW(g_title, g_uninstall ? L"Uninstall stopped" : L"Install stopped");
        text = g_error + L"\n\nClose uAndroid Webcam (and OBS, if it uses the camera) and try again.";
        SetWindowTextW(g_ok, L"Close");
        break;
    case AskRemove:
        SetWindowTextW(g_title, L"Uninstall uAndroid Webcam");
        text = L"Removes the app, its shortcuts and the uAndroid Camera (the Windows camera asks for "
               L"administrator rights once). The phone app stays on the phone.";
        SetWindowTextW(g_check[0], L"Also delete my profiles and settings");
        SetCheck(g_check[0], false);
        Show(g_check[0], true);
        SetWindowTextW(g_ok, L"Uninstall");
        height = 62;
        break;
    case Removed:
        SetWindowTextW(g_title, L"uAndroid Webcam was removed");
        text = g_uninstallNote.empty() ? L"Thanks for using it." : g_uninstallNote;
        SetWindowTextW(g_ok, L"Close");
        break;
    }
    Place(g_text, 88, top, 430, height);
    SetWindowTextW(g_text, text.c_str());
    if (done)
    {
        g_animStart = GetTickCount64();
        SetTimer(g_wnd, 1, 15, nullptr);
    }
    InvalidateRect(g_wnd, nullptr, TRUE);
    SetFocus(g_ok);
}

static std::wstring RunJob()
{
    std::wstring err = g_uninstall ? DoUninstall() : DoInstall();
    Log(L"result: %s", err.empty() ? L"ok" : err.c_str());
    return err;
}

static DWORD WINAPI Worker(LPVOID)
{
    CoInitializeEx(nullptr, COINIT_APARTMENTTHREADED);
    std::wstring err = RunJob();
    CoUninitialize();
    g_error = err;
    PostMessageW(g_wnd, WM_APP + 2, err.empty() ? 1 : 0, 0);
    return 0;
}

static void Start()
{
    g_busy = true;
    GoTo(Working);
    HANDLE t = CreateThread(nullptr, 0, Worker, nullptr, 0, nullptr);
    if (t)
        CloseHandle(t);
}

static void OpenApp()
{
    std::wstring dir = InstallDir(), exe = dir + L"\\" + EXE;
    ShellExecuteW(nullptr, nullptr, exe.c_str(), nullptr, dir.c_str(), SW_SHOWNORMAL);
}

static void Finish()
{
    Shortcut(DesktopLink(), Checked(g_check[0]));
    Shortcut(StartLink(), Checked(g_check[1]));
    SHChangeNotify(SHCNE_ASSOCCHANGED, SHCNF_IDLIST, nullptr, nullptr);
    if (Checked(g_check[2]))
        OpenApp();
}

static LRESULT CALLBACK WndProc(HWND w, UINT msg, WPARAM wp, LPARAM lp)
{
    switch (msg)
    {
    case WM_COMMAND:
        if (g_preview)
        {
            if (LOWORD(wp) == IDOK || LOWORD(wp) == IDCANCEL || LOWORD(wp) == ID_EXTRA)
                DestroyWindow(w);
            return 0;
        }
        if (LOWORD(wp) == IDOK)
        {
            if (g_page == Welcome && g_installed == UpToDate)
            {
                OpenApp();
                DestroyWindow(w);
            }
            else if (g_page == Welcome)
                Start();
            else if (g_page == AskRemove)
            {
                g_removeData = Checked(g_check[0]);
                Start();
            }
            else if (g_page == Finished)
            {
                Finish();
                DestroyWindow(w);
            }
            else if (g_page != Working)
                DestroyWindow(w);
        }
        else if (LOWORD(wp) == ID_EXTRA && g_page == Welcome && !g_busy)
            Start();        // Reinstall
        else if (LOWORD(wp) == IDCANCEL && !g_busy)
            DestroyWindow(w);
        return 0;
    case WM_APP + 1:
        SendMessageW(g_bar, PBM_SETPOS, g_progress.percent, 0);
        SetWindowTextW(g_status, g_progress.Text().c_str());
        return 0;
    case WM_APP + 2:
        g_busy = false;
        GoTo(wp ? (g_uninstall ? Removed : Finished) : Failed);
        return 0;
    case WM_TIMER:
    {
        RECT r{S(24), S(22), S(72), S(70)};
        InvalidateRect(w, &r, FALSE);
        if (GetTickCount64() - g_animStart > ANIM_MS + 50)
            KillTimer(w, 1);
        return 0;
    }
    case WM_PAINT:
    {
        PAINTSTRUCT ps;
        HDC dc = BeginPaint(w, &ps);
        if (g_page == Finished || g_page == Removed)
            DrawCheck(dc, S(24), S(22), S(48), (double)(GetTickCount64() - g_animStart) / ANIM_MS);
        else if (g_page == Welcome && g_installed == UpToDate)
            DrawCheck(dc, S(88), S(70), S(18), 1.0);
        EndPaint(w, &ps);
        return 0;
    }
    case WM_CTLCOLORSTATIC:
        if ((HWND)lp == g_state && g_installed == UpToDate)
            SetTextColor((HDC)wp, RGB(0x1A, 0x7F, 0x37));
        SetBkColor((HDC)wp, GetSysColor(COLOR_WINDOW));
        return (LRESULT)GetSysColorBrush(COLOR_WINDOW);
    case WM_CLOSE:
        if (g_busy)
            return 0;
        if (g_page == Finished && !g_preview)
            Finish();       // closing the last page keeps what is ticked
        DestroyWindow(w);
        return 0;
    case WM_DESTROY:
        PostQuitMessage(0);
        return 0;
    }
    return DefWindowProcW(w, msg, wp, lp);
}

static int RunWindow()
{
    INITCOMMONCONTROLSEX icc{sizeof(icc), ICC_PROGRESS_CLASS | ICC_STANDARD_CLASSES};
    InitCommonControlsEx(&icc);
    Gdiplus::GdiplusStartupInput gdi;
    ULONG_PTR gdiToken = 0;
    Gdiplus::GdiplusStartup(&gdiToken, &gdi, nullptr);
    g_dpi = GetDpiForSystem();
    NONCLIENTMETRICSW ncm{sizeof(ncm)};
    SystemParametersInfoForDpi(SPI_GETNONCLIENTMETRICS, sizeof(ncm), &ncm, 0, g_dpi);
    g_font = CreateFontIndirectW(&ncm.lfMessageFont);
    LOGFONTW big = ncm.lfMessageFont;
    big.lfHeight = -S(21);
    big.lfWeight = FW_SEMIBOLD;
    g_big = CreateFontIndirectW(&big);

    HICON icon = (HICON)LoadImageW(g_inst, MAKEINTRESOURCEW(1), IMAGE_ICON, S(48), S(48), 0);
    WNDCLASSEXW wc{sizeof(wc)};
    wc.lpfnWndProc = WndProc;
    wc.hInstance = g_inst;
    wc.hCursor = LoadCursorW(nullptr, IDC_ARROW);
    wc.hbrBackground = GetSysColorBrush(COLOR_WINDOW);
    wc.lpszClassName = L"uAndroidWebcamSetup";
    wc.hIcon = (HICON)LoadImageW(g_inst, MAKEINTRESOURCEW(1), IMAGE_ICON, GetSystemMetricsForDpi(SM_CXICON, g_dpi),
                                 GetSystemMetricsForDpi(SM_CYICON, g_dpi), 0);
    wc.hIconSm = (HICON)LoadImageW(g_inst, MAKEINTRESOURCEW(1), IMAGE_ICON,
                                   GetSystemMetricsForDpi(SM_CXSMICON, g_dpi),
                                   GetSystemMetricsForDpi(SM_CYSMICON, g_dpi), 0);
    RegisterClassExW(&wc);

    RECT r{0, 0, S(WIDTH), S(HEIGHT)};
    DWORD style = WS_OVERLAPPED | WS_CAPTION | WS_SYSMENU | WS_MINIMIZEBOX;
    AdjustWindowRectExForDpi(&r, style, FALSE, 0, g_dpi);
    int ww = r.right - r.left, wh = r.bottom - r.top;
    g_wnd = CreateWindowExW(0, wc.lpszClassName, g_uninstall ? L"uAndroid Webcam - Uninstall" : L"uAndroid Webcam Setup",
                            style, (GetSystemMetrics(SM_CXSCREEN) - ww) / 2, (GetSystemMetrics(SM_CYSCREEN) - wh) / 2,
                            ww, wh, nullptr, nullptr, g_inst, nullptr);

    g_icon = Make(L"STATIC", L"", SS_ICON | SS_REALSIZECONTROL | WS_VISIBLE, 24, 22, 48, 48);
    SendMessageW(g_icon, STM_SETICON, (WPARAM)icon, 0);
    g_title = Make(L"STATIC", L"", WS_VISIBLE | SS_LEFT | SS_NOPREFIX, 88, 30, 430, 32);
    SendMessageW(g_title, WM_SETFONT, (WPARAM)g_big, TRUE);
    g_state = Make(L"STATIC", L"", SS_LEFT | SS_NOPREFIX, 88, 70, 430, 36);
    g_text = Make(L"STATIC", L"", WS_VISIBLE | SS_LEFT | SS_NOPREFIX, 88, 72, 430, 100);
    for (int i = 0; i < 3; i++)
        g_check[i] = Make(L"BUTTON", L"", BS_AUTOCHECKBOX | WS_TABSTOP, 88, 142 + i * 28, 380, 24, 100 + i);
    g_bar = Make(PROGRESS_CLASSW, L"", 0, 88, 160, 430, 16);
    SendMessageW(g_bar, PBM_SETRANGE32, 0, 100);
    g_status = Make(L"STATIC", L"", SS_LEFT | SS_NOPREFIX, 88, 184, 430, 24);
    g_extra = Make(L"BUTTON", L"Reinstall", BS_PUSHBUTTON | WS_TABSTOP, 216, HEIGHT - 48, 96, 30, ID_EXTRA);
    g_ok = Make(L"BUTTON", L"", BS_DEFPUSHBUTTON | WS_TABSTOP | WS_VISIBLE, 320, HEIGHT - 48, 96, 30, IDOK);
    g_cancel = Make(L"BUTTON", L"Cancel", BS_PUSHBUTTON | WS_TABSTOP | WS_VISIBLE, 424, HEIGHT - 48, 96, 30, IDCANCEL);
    g_progress.notify = g_wnd;

    GoTo(g_first);
    ShowWindow(g_wnd, SW_SHOWNORMAL);
    SetForegroundWindow(g_wnd);
    MSG m;
    while (GetMessageW(&m, nullptr, 0, 0))
    {
        if (!IsDialogMessageW(g_wnd, &m))
        {
            TranslateMessage(&m);
            DispatchMessageW(&m);
        }
    }
    Gdiplus::GdiplusShutdown(gdiToken);
    return g_error.empty() ? 0 : 1;
}

// uninstall.exe lives in the folder it deletes: it runs a temporary copy of itself instead,
// which removes itself a moment after it exits.
static bool HandOffFromInstallDir(const std::wstring& args)
{
    std::wstring self = Lower(SelfPath()), dir = Lower(InstallDir()) + L"\\";
    if (self.rfind(dir, 0) != 0)
        return false;
    wchar_t tmp[MAX_PATH];
    GetTempPathW(MAX_PATH, tmp);
    std::wstring copy = std::wstring(tmp) + L"uAndroid Webcam uninstall.exe";
    if (!CopyFileW(SelfPath().c_str(), copy.c_str(), FALSE))
        return false;
    std::wstring cmd = L"\"" + copy + L"\" " + args + L" /temp";
    STARTUPINFOW si{sizeof(si)};
    PROCESS_INFORMATION pi{};
    if (!CreateProcessW(nullptr, cmd.data(), nullptr, nullptr, FALSE, 0, nullptr, tmp, &si, &pi))
        return false;
    CloseHandle(pi.hThread);
    CloseHandle(pi.hProcess);
    return true;
}

static void DeleteSelfLater()
{
    std::wstring cmd = L"cmd.exe /c ping 127.0.0.1 -n 3 > nul & del /f /q \"" + SelfPath() + L"\"";
    STARTUPINFOW si{sizeof(si)};
    PROCESS_INFORMATION pi{};
    if (CreateProcessW(nullptr, cmd.data(), nullptr, nullptr, FALSE, CREATE_NO_WINDOW, nullptr, nullptr, &si, &pi))
    {
        CloseHandle(pi.hThread);
        CloseHandle(pi.hProcess);
    }
}

int WINAPI wWinMain(HINSTANCE inst, HINSTANCE, PWSTR cmdline, int)
{
    g_inst = inst;
    std::wstring args = Lower(cmdline ? cmdline : L"");
    g_uninstall = args.find(L"/uninstall") != std::wstring::npos;
    bool quiet = args.find(L"/quiet") != std::wstring::npos;
    bool temp = args.find(L"/temp") != std::wstring::npos;
    if (g_uninstall && !temp && HandOffFromInstallDir(cmdline))
        return 0;
    CoInitializeEx(nullptr, COINIT_APARTMENTTHREADED);
    ReadInstalled();
    g_first = g_uninstall ? AskRemove : Welcome;
    size_t pv = args.find(L"/preview=");
    if (pv != std::wstring::npos)
    {
        std::wstring what = args.substr(pv + 9);
        what = what.substr(0, what.find_first_of(L" 	"));
        g_preview = true;
        quiet = temp = false;
        g_installedVersion = L"1.0";
        if (what == L"new")
            g_installed = NotInstalled, g_update = false;
        else if (what == L"older")
            g_installed = Older, g_update = true;
        else if (what == L"uptodate")
            g_installed = UpToDate, g_update = true;
        else if (what == L"newer")
            g_installed = Newer, g_update = true, g_installedVersion = L"9.9";
        else if (what == L"finished")
            g_first = Finished;
        else if (what == L"removed")
            g_first = Removed, g_uninstall = true;
        else if (what == L"remove")
            g_first = AskRemove, g_uninstall = true;
    }
    int code;
    if (quiet)
    {
        std::wstring err = RunJob();
        if (err.empty() && !g_uninstall)
        {
            Shortcut(DesktopLink(), true);
            Shortcut(StartLink(), true);
        }
        code = err.empty() ? 0 : 1;
    }
    else
        code = RunWindow();
    CoUninitialize();
    if (temp)
        DeleteSelfLater();
    return code;
}
