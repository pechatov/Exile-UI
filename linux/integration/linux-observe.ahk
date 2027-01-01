; One fixed-size, single-writer mapping per AHK process. No requests or waits.
; Event IDs and the byte layout are defined in input_observer.py.
LinuxObserveInit(source)
{
    local
    global linuxObserveView
    EnvGet, dir, EXILE_UI_INPUT_DIR
    If !dir
        Return 0
    file := DllCall("CreateFileW", "WStr", dir "\" source, "UInt", 0xC0000000, "UInt", 7
        , "Ptr", 0, "UInt", 3, "UInt", 0, "Ptr", 0, "Ptr")
    If (!file || file = -1)
        Return 0
    mapping := DllCall("CreateFileMappingW", "Ptr", file, "Ptr", 0, "UInt", 4
        , "UInt", 0, "UInt", 0, "Ptr", 0, "Ptr")
    DllCall("CloseHandle", "Ptr", file)
    If !mapping
        Return 0
    linuxObserveView := DllCall("MapViewOfFile", "Ptr", mapping, "UInt", 2
        , "UInt", 0, "UInt", 0, "UPtr", 2052, "Ptr")
    DllCall("CloseHandle", "Ptr", mapping)
    Return !!linuxObserveView
}

LinuxObserve(code, delay := 0)
{
    local
    global linuxObserveView, game
    static keys := ["LShift","RShift","LControl","RControl","LAlt","RAlt"]
    If !linuxObserveView
        Return
    ; AHK v1 propagates a blank operand through the entire packed value.
    mask := 0, hook := 0, focused := 0
    If (code <= 20 || (code >= 32 && code < 40))
    {
        For i, key in keys
        {
            If (DllCall("GetAsyncKeyState", "Int", 159 + i, "Short") & 0x8000)
                mask |= 1 << (i - 1)
            If GetKeyState(key, "P")
                hook |= 1 << (i - 1)
        }
        focused := (DllCall("GetForegroundWindow", "Ptr") = game)
    }
    If (code >= 40)
        value := code | (Min(65535, Max(0, delay)) << 8)
    Else
        value := code | (mask << 8) | (focused << 16) | (hook << 24)
    count := NumGet(linuxObserveView + 0, 0, "UInt")
    slot := linuxObserveView + 4 + Mod(count, 256) * 8
    NumPut(value, slot + 0, 4, "UInt")
    NumPut(count + 1, slot + 0, 0, "UInt")
    NumPut(count + 1, linuxObserveView + 0, 0, "UInt")
}
