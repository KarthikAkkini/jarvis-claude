"""Is Karthik on a call? Looks at which programs are using the microphone right now (Windows' own list of
recording sessions), so it works for Claude, WhatsApp, Zoom, Teams or a call in a browser. It never hears any audio."""
import ctypes, ctypes.wintypes as wt, logging, os, time

ole32 = ctypes.windll.ole32
ole32.CoCreateInstance.argtypes = [ctypes.c_void_p, ctypes.c_void_p, wt.DWORD, ctypes.c_void_p, ctypes.c_void_p]
k32 = ctypes.WinDLL("kernel32", use_last_error=True)
k32.OpenProcess.restype = wt.HANDLE
k32.QueryFullProcessImageNameW.argtypes = [wt.HANDLE, wt.DWORD, wt.LPWSTR, ctypes.POINTER(wt.DWORD)]
k32.CloseHandle.argtypes = [wt.HANDLE]
# Programs that hold the microphone without it being a call (Jarvis itself, dictation, recorders, sound drivers).
NOT_CALLS = {"python", "pythonw", "handy", "obs64", "obs32", "audacity", "resolve", "capcut", "svchost", "audiodg",
             "rtkuwp", "acerpurifiedvoiceapp", "nvidia broadcast", "searchhost", "textinputhost", "voiceaccess", ""}


def _guid(s):
    g = (ctypes.c_byte * 16)()
    ole32.CLSIDFromString(ctypes.c_wchar_p("{%s}" % s), ctypes.byref(g))
    return g


def _call(obj, index, *args):
    """Calls method number index of a COM object; raises on failure."""
    table = ctypes.cast(ctypes.cast(obj, ctypes.POINTER(ctypes.c_void_p))[0], ctypes.POINTER(ctypes.c_void_p))
    hr = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, *[type(a) for a in args])(table[index])(obj, *args)
    if hr < 0:
        raise OSError("COM error %#x" % (hr & 0xffffffff))
    return hr


def _release(obj):
    if obj:
        table = ctypes.cast(ctypes.cast(obj, ctypes.POINTER(ctypes.c_void_p))[0], ctypes.POINTER(ctypes.c_void_p))
        ctypes.WINFUNCTYPE(ctypes.c_ulong, ctypes.c_void_p)(table[2])(obj)


def _exe(pid):
    h = k32.OpenProcess(0x1000, False, pid)
    if not h:
        return ""
    try:
        b, n = ctypes.create_unicode_buffer(600), wt.DWORD(600)
        k32.QueryFullProcessImageNameW(h, 0, b, ctypes.byref(n))
        return os.path.splitext(os.path.basename(b.value))[0].lower()
    finally:
        k32.CloseHandle(h)


def recording():
    """Names of the programs recording from any microphone right now, like {'claude', 'pythonw3.13'}."""
    P = ctypes.c_void_p
    out, held = set(), []

    def got(obj, index, *args):
        p = P(); _call(obj, index, *args, ctypes.pointer(p)); held.append(p.value); return p.value
    ole32.CoInitializeEx(None, 0)
    try:
        en = P()
        if ole32.CoCreateInstance(_guid("BCDE0395-E52F-467C-8E3D-C4579291692E"), None, 23,
                                  _guid("A95664D2-9614-4F35-A746-DE8DB63617E6"), ctypes.byref(en)) < 0:
            return out
        held.append(en.value)
        devices = got(en.value, 3, ctypes.c_int(1), wt.DWORD(1))          # microphones that are active
        n = wt.UINT(); _call(devices, 3, ctypes.pointer(n))
        iid2 = _guid("77AA99A0-1BD6-484F-8BC7-2C654C9A9B6F")
        ctl2 = _guid("BFB7FF88-7239-4FC9-8FA2-07C950BE9C6D")
        for i in range(n.value):
            dev = got(devices, 4, wt.UINT(i))
            man = got(dev, 3, ctypes.pointer(iid2), wt.DWORD(23), P(None))
            ses = got(man, 5)
            m = ctypes.c_int(); _call(ses, 3, ctypes.pointer(m))
            for j in range(m.value):
                c = got(ses, 4, ctypes.c_int(j))
                st = ctypes.c_int(); _call(c, 3, ctypes.pointer(st))
                if st.value != 1:                                          # 1 = recording now
                    continue
                c2, pid = got(c, 0, ctypes.pointer(ctl2)), wt.DWORD()
                _call(c2, 14, ctypes.pointer(pid)); out.add(_exe(pid.value))
        return out
    finally:
        for o in reversed(held):
            _release(o)
        ole32.CoUninitialize()


_last = [0.0, None]


def on_call(fresh=2.0):
    """The program Karthik is on a call with ('claude', 'zoom', 'brave', ...), or None. Kept for a moment."""
    if time.time() - _last[0] > fresh:
        try:
            r = {x for x in recording() if x not in NOT_CALLS and not x.startswith("python")}
            _last[1] = "claude" if "claude" in r else next(iter(sorted(r)), None)
        except Exception:
            logging.exception("call check"); _last[1] = None
        _last[0] = time.time()
    return _last[1]


if __name__ == "__main__":
    t = time.time(); print("recording now:", recording(), "| call:", on_call(), "| %.3f s" % (time.time() - t))
