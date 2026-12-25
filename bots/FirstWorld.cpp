// See FirstWorld.h. The lock is found without any fixed address: for a moment, the program's import of
// LeaveCriticalSection goes through SeenLeave, which notes the critical section its update loop releases at every turn.

#define _WIN32_WINNT 0x0501
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <stdio.h>
#include "FirstWorld.h"

namespace {

typedef VOID(WINAPI* LeaveFn)(LPCRITICAL_SECTION);

const DWORD kFindMs = 10000;   // the update loop turns every 10 ms
const DWORD kTakeMs = 10000;
const int kTurns = 3;          // releases in a row by the same other thread

LeaveFn g_realLeave = 0;
DWORD g_windowThread = 0;
DWORD g_seenThread = 0;
LPCRITICAL_SECTION g_seen = 0;
int g_seenCount = 0;
LPCRITICAL_SECTION volatile g_found = 0;

VOID WINAPI SeenLeave(LPCRITICAL_SECTION cs)
{
    const DWORD me = GetCurrentThreadId();
    if (!g_found && me != g_windowThread && (!g_seenThread || g_seenThread == me))
    {
        g_seenThread = me;
        g_seenCount = cs == g_seen ? g_seenCount + 1 : 1;
        g_seen = cs;
        if (g_seenCount >= kTurns)
            g_found = cs;
    }
    g_realLeave(cs);
}

// The import slot of LeaveCriticalSection in the server program (0 = none)
DWORD* LeaveSlot()
{
    BYTE* base = (BYTE*)GetModuleHandleA(0);
    IMAGE_NT_HEADERS* nt = (IMAGE_NT_HEADERS*)(base + ((IMAGE_DOS_HEADER*)base)->e_lfanew);
    const IMAGE_DATA_DIRECTORY& dir = nt->OptionalHeader.DataDirectory[IMAGE_DIRECTORY_ENTRY_IMPORT];
    if (!dir.VirtualAddress)
        return 0;
    for (IMAGE_IMPORT_DESCRIPTOR* d = (IMAGE_IMPORT_DESCRIPTOR*)(base + dir.VirtualAddress); d->Name; ++d)
    {
        if (_stricmp((const char*)(base + d->Name), "KERNEL32.dll") || !d->OriginalFirstThunk)
            continue;
        IMAGE_THUNK_DATA* names = (IMAGE_THUNK_DATA*)(base + d->OriginalFirstThunk);
        IMAGE_THUNK_DATA* iat = (IMAGE_THUNK_DATA*)(base + d->FirstThunk);
        for (; names->u1.AddressOfData; ++names, ++iat)
            if (!IMAGE_SNAP_BY_ORDINAL(names->u1.Ordinal) &&
                !strcmp((const char*)((IMAGE_IMPORT_BY_NAME*)(base + names->u1.AddressOfData))->Name, "LeaveCriticalSection"))
                return (DWORD*)&iat->u1.Function;
    }
    return 0;
}

bool SetSlot(DWORD* slot, DWORD value)
{
    DWORD old;
    if (!VirtualProtect(slot, sizeof(*slot), PAGE_READWRITE, &old))
        return false;
    InterlockedExchange((volatile LONG*)slot, (LONG)value);
    VirtualProtect(slot, sizeof(*slot), old, &old);
    return true;
}

void Note(const char* what, DWORD ms)
{
    if (FILE* f = fopen("avp2bots_crash.txt", "a"))
    {
        fprintf(f, "first world: %s (%lu ms)\n", what, (unsigned long)ms);
        fclose(f);
    }
}

} // namespace

FirstWorldLock::FirstWorldLock() : m_cs(0)
{
    const DWORD t0 = GetTickCount();
    DWORD* slot = LeaveSlot();
    if (slot && !g_realLeave)
    {
        g_windowThread = GetCurrentThreadId();
        g_realLeave = (LeaveFn)(UINT_PTR)*slot;
        if (SetSlot(slot, (DWORD)(UINT_PTR)SeenLeave))
        {
            while (!g_found && GetTickCount() - t0 < kFindMs)
                Sleep(1);
            SetSlot(slot, (DWORD)(UINT_PTR)g_realLeave);
        }
    }
    LPCRITICAL_SECTION cs = g_found;
    const DWORD t1 = GetTickCount();
    // never a blind wait: the update thread may itself be waiting for this window
    while (cs && !m_cs && GetTickCount() - t1 < kTakeMs)
        if (TryEnterCriticalSection(cs))
            m_cs = cs;
        else
            Sleep(0);
    Note(m_cs ? "engine lock held" : cs ? "engine lock busy, loading without it" : "engine lock not found, loading without it",
         GetTickCount() - t0);
}

FirstWorldLock::~FirstWorldLock()
{
    if (m_cs)
        LeaveCriticalSection((LPCRITICAL_SECTION)m_cs);
}
