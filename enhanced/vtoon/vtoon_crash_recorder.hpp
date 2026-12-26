#pragma once
// What the game was doing when its heap broke. On 26/12/2026 the Enhanced died while it loaded in about one start of ten (exception 0xC0000374, heap corruption, always at
// the same place of ntdll): the code that corrupted the heap ran earlier and only a stack of who tripped over it, with the modules, says whose block it was.
// A vectored handler (it runs before the game's own handlers) writes, for that one exception, a text file with the stack of the thread and a minidump
// (stacks, thread info and modules, no memory pointed to by the stacks), both beside the plugin: VToonTrace_crash_<hhmmss>.txt / .dmp. This code allocates nothing
// and loads nothing on the way (dbghelp.dll is loaded in Install, long before): the heap is the one thing that cannot be trusted at that moment, and the loader
// lock may be held by another thread. The text file comes first, with no allocation at all; MiniDumpWriteDump may still allocate on its own, which is why it
// comes last. Off with `crash_report = 0` in VToonTrace.ini.
#include <windows.h>
#include <dbghelp.h>

#include <cstdio>
#include <cwchar>

namespace vtoon_crash {

using DumpFn = BOOL(WINAPI*)(HANDLE, DWORD, HANDLE, MINIDUMP_TYPE, PMINIDUMP_EXCEPTION_INFORMATION, PMINIDUMP_USER_STREAM_INFORMATION, PMINIDUMP_CALLBACK_INFORMATION);
inline wchar_t g_folder[MAX_PATH]{};
inline volatile LONG g_written = 0;
inline DumpFn g_dump = nullptr;  // MiniDumpWriteDump, resolved by Install

// The bytes of a snprintf result that really are in the buffer (a negative result is an error, a result at or over the size was cut).
inline DWORD Written(int result, size_t size) {
    return result < 0 ? 0u : static_cast<DWORD>(static_cast<size_t>(result) >= size ? size - 1 : static_cast<size_t>(result));
}

inline const wchar_t* BaseName(const wchar_t* path) {
    const wchar_t* name = path;
    for (const wchar_t* cursor = path; *cursor; ++cursor)
        if (*cursor == L'\\' || *cursor == L'/') name = cursor + 1;
    return name;
}

inline void WriteStack(HANDLE file, const EXCEPTION_POINTERS* info) {
    char line[512];
    const int first = std::snprintf(line, sizeof(line), "exception 0x%08lX at %p, thread %lu, process %lu\r\nparameters: %llX %llX\r\n", info->ExceptionRecord->ExceptionCode,
                               info->ExceptionRecord->ExceptionAddress, GetCurrentThreadId(), GetCurrentProcessId(),
                               static_cast<unsigned long long>(info->ExceptionRecord->NumberParameters > 0 ? info->ExceptionRecord->ExceptionInformation[0] : 0),
                               static_cast<unsigned long long>(info->ExceptionRecord->NumberParameters > 1 ? info->ExceptionRecord->ExceptionInformation[1] : 0));
    DWORD done = 0;
    WriteFile(file, line, Written(first, sizeof(line)), &done, nullptr);
    void* frames[62];
    const USHORT count = CaptureStackBackTrace(0, 62, frames, nullptr);
    for (USHORT index = 0; index < count; ++index) {
        HMODULE module{};
        wchar_t path[MAX_PATH]{};
        const bool known = GetModuleHandleExW(GET_MODULE_HANDLE_EX_FLAG_FROM_ADDRESS | GET_MODULE_HANDLE_EX_FLAG_UNCHANGED_REFCOUNT, static_cast<LPCWSTR>(frames[index]), &module) &&
                           GetModuleFileNameW(module, path, MAX_PATH);
        const int length = std::snprintf(line, sizeof(line), "#%02u %p %ls+0x%llX\r\n", static_cast<unsigned>(index), frames[index], known ? BaseName(path) : L"?",
                               known ? static_cast<unsigned long long>(reinterpret_cast<uintptr_t>(frames[index]) - reinterpret_cast<uintptr_t>(module)) : 0ull);
        WriteFile(file, line, Written(length, sizeof(line)), &done, nullptr);
    }
}

inline void WriteDump(const wchar_t* path, EXCEPTION_POINTERS* info) {
    const DumpFn dump = g_dump;
    if (!dump) return;
    const HANDLE file = CreateFileW(path, GENERIC_WRITE, 0, nullptr, CREATE_ALWAYS, FILE_ATTRIBUTE_NORMAL, nullptr);
    if (file == INVALID_HANDLE_VALUE) return;
    MINIDUMP_EXCEPTION_INFORMATION exception{GetCurrentThreadId(), info, FALSE};
    dump(GetCurrentProcess(), GetCurrentProcessId(), file, static_cast<MINIDUMP_TYPE>(MiniDumpWithThreadInfo | MiniDumpWithUnloadedModules),
         &exception, nullptr, nullptr);
    CloseHandle(file);
}

inline LONG CALLBACK Handler(EXCEPTION_POINTERS* info) {
    if (info->ExceptionRecord->ExceptionCode != 0xC0000374u) return EXCEPTION_CONTINUE_SEARCH;  // STATUS_HEAP_CORRUPTION: nothing else is of interest here
    if (InterlockedExchange(&g_written, 1)) return EXCEPTION_CONTINUE_SEARCH;
    SYSTEMTIME now;
    GetLocalTime(&now);
    wchar_t path[MAX_PATH + 48]{};
    std::swprintf(path, MAX_PATH + 48, L"%lsVToonTrace_crash_%02d%02d%02d.txt", g_folder, now.wHour, now.wMinute, now.wSecond);
    const HANDLE file = CreateFileW(path, GENERIC_WRITE, FILE_SHARE_READ, nullptr, CREATE_ALWAYS, FILE_ATTRIBUTE_NORMAL, nullptr);
    if (file != INVALID_HANDLE_VALUE) {
        WriteStack(file, info);
        CloseHandle(file);
    }
    std::swprintf(path, MAX_PATH + 48, L"%lsVToonTrace_crash_%02d%02d%02d.dmp", g_folder, now.wHour, now.wMinute, now.wSecond);
    WriteDump(path, info);
    return EXCEPTION_CONTINUE_SEARCH;
}

// `folder`: the folder of the plugin, with a trailing backslash.
inline bool Install(const wchar_t* folder) {
    if (!folder || !*folder) return false;
    wcsncpy_s(g_folder, MAX_PATH, folder, _TRUNCATE);
    const HMODULE library = LoadLibraryW(L"dbghelp.dll");  // here, not in the handler: with a broken heap and the loader lock maybe held by another thread this could hang
    g_dump = library ? reinterpret_cast<DumpFn>(GetProcAddress(library, "MiniDumpWriteDump")) : nullptr;
    return AddVectoredExceptionHandler(1, Handler) != nullptr;
}

}  // namespace vtoon_crash
