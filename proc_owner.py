"""Print the SID of the Windows account that owns a process. Usage: proc_owner.py PID
Used by the Synapse launcher to tell whether a localhost listener belongs to the current account.
Standard library only (ctypes)."""
import ctypes
import sys
from ctypes import wintypes

PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
TOKEN_QUERY = 0x0008

k32 = ctypes.WinDLL("kernel32", use_last_error=True)
a32 = ctypes.WinDLL("advapi32", use_last_error=True)

k32.OpenProcess.restype = wintypes.HANDLE
k32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
a32.OpenProcessToken.argtypes = [wintypes.HANDLE, wintypes.DWORD, ctypes.POINTER(wintypes.HANDLE)]
a32.GetTokenInformation.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD)]
a32.ConvertSidToStringSidW.argtypes = [ctypes.c_void_p, ctypes.POINTER(wintypes.LPWSTR)]


def owner_sid(pid):
    h = k32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not h:
        return None
    tok = wintypes.HANDLE()
    try:
        if not a32.OpenProcessToken(h, TOKEN_QUERY, ctypes.byref(tok)):
            return None
        size = wintypes.DWORD(0)
        a32.GetTokenInformation(tok, 1, None, 0, ctypes.byref(size))
        buf = ctypes.create_string_buffer(size.value)
        if not a32.GetTokenInformation(tok, 1, buf, size, ctypes.byref(size)):
            return None
        sid_ptr = ctypes.cast(buf, ctypes.POINTER(ctypes.c_void_p))[0]
        out = wintypes.LPWSTR()
        if not a32.ConvertSidToStringSidW(sid_ptr, ctypes.byref(out)):
            return None
        s = out.value
        k32.LocalFree(out)
        return s
    finally:
        if tok:
            k32.CloseHandle(tok)
        k32.CloseHandle(h)


if __name__ == "__main__":
    s = owner_sid(int(sys.argv[1]))
    if not s:
        sys.exit(1)
    print(s)
