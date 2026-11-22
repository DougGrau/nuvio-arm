// Native ARM64 launcher for the portable Windows distribution.
#ifndef UNICODE
#define UNICODE
#endif
#ifndef _UNICODE
#define _UNICODE
#endif
#include <windows.h>
#include <string>
#include <vector>

static std::wstring quote(const std::wstring& value) {
    std::wstring result = L"\"";
    unsigned slashes = 0;
    for (wchar_t character : value) {
        if (character == L'\\') { ++slashes; continue; }
        result.append(slashes * (character == L'"' ? 2 : 1), L'\\');
        slashes = 0;
        if (character == L'"') result += L'\\';
        result += character;
    }
    result.append(slashes * 2, L'\\');
    return result + L'"';
}

int WINAPI wWinMain(HINSTANCE, HINSTANCE, PWSTR arguments, int) {
    std::vector<wchar_t> filename(32768);
    DWORD size = GetModuleFileNameW(nullptr, filename.data(), filename.size());
    if (!size || size >= filename.size()) return 1;
    std::wstring root(filename.data(), size);
    root.resize(root.find_last_of(L"\\/"));
    const std::wstring java = root + L"\\runtime\\bin\\javaw.exe";
    const std::wstring native = root + L"\\app\\resources\\native\\windows";
    if (GetFileAttributesW(java.c_str()) == INVALID_FILE_ATTRIBUTES) {
        MessageBoxW(nullptr, L"Extract the complete Nuvio ZIP to a folder before launching Nuvio.exe. The bundled Java runtime is missing.", L"Nuvio ARM - By Pugs", MB_ICONERROR);
        return 1;
    }
    DWORD pathSize = GetEnvironmentVariableW(L"PATH", nullptr, 0);
    std::vector<wchar_t> oldPath(pathSize + 1, 0);
    GetEnvironmentVariableW(L"PATH", oldPath.data(), oldPath.size());
    std::wstring path = native + L";" + root + L"\\runtime\\bin;" + oldPath.data();
    SetEnvironmentVariableW(L"PATH", path.c_str());
    std::wstring command = quote(java);
    for (const auto& argument : std::vector<std::wstring>{
        L"--enable-native-access=ALL-UNNAMED",
        L"--add-opens=java.desktop/java.awt=ALL-UNNAMED",
        L"--add-opens=java.desktop/java.awt.event=ALL-UNNAMED",
        L"--add-opens=java.desktop/sun.awt.windows=ALL-UNNAMED",
        L"-Dnuvio.updates.disabled=true",
        L"-Dcompose.application.home=" + root + L"\\app",
        L"-Dcompose.application.resources.dir=" + root + L"\\app\\resources",
        L"-Djava.library.path=" + native,
        L"-cp", root + L"\\app\\*", L"com.nuvio.app.MainKt"
    }) command += L" " + quote(argument);
    if (arguments && *arguments) command += L" " + std::wstring(arguments);
    STARTUPINFOW startup{};
    startup.cb = sizeof(startup);
    PROCESS_INFORMATION process{};
    if (!CreateProcessW(java.c_str(), command.data(), nullptr, nullptr, FALSE, 0,
                        nullptr, root.c_str(), &startup, &process)) {
        std::wstring message = L"Nuvio could not start (Windows error " +
            std::to_wstring(GetLastError()) + L"). Run Nuvio-debug.cmd for diagnostics.";
        MessageBoxW(nullptr, message.c_str(), L"Nuvio ARM - By Pugs", MB_ICONERROR);
        return 1;
    }
    CloseHandle(process.hThread);
    CloseHandle(process.hProcess);
    return 0;
}
