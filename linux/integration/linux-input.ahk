; The Proton container can see the private session spool but not the host socket.
; Publish only complete files. No request contains arbitrary keys or commands.
InputPublish(path, text)
{
    local
    tmp := path ".part"
    out := FileOpen(tmp, "w", "UTF-8-RAW")
    If !IsObject(out)
        Return 0
    out.Write(text)
    out.Close()
    ; FileMove with overwrite may unlink the old sample before renaming.
    ; A reader in that gap would drop the panel and release Mouse4/5.
    Return DllCall("MoveFileExW", "WStr", tmp, "WStr", path, "UInt", 1)
}

InputMask()
{
    local
    mask := 0
    Loop, 6
        If (DllCall("GetAsyncKeyState", "Int", 159 + A_Index, "Short") & 0x8000)
            mask |= 1 << (A_Index-1)
    Return mask
}

InputMouseBusy()
{
    For _, vk in [1, 2, 4, 5, 6]
        If (DllCall("GetAsyncKeyState", "Int", vk, "Short") & 0x8000)
            Return 1
    Return 0
}

InputState()
{
    local
    global game, focusGeneration, grids, armed, control
    static last := 0
    tick := DllCall("GetTickCount64", "Int64")
    If (tick - last < 40)
        Return
    last := tick
    If (!FileExist(control "\alive") || !InventoryFocused() || !InventoryServiceReady())
    {
        FileDelete, % control "\state"
        Return
    }
    data := tick " " (game + 0) " " focusGeneration " " InputMask()
    If armed
        For name, g in grids
            If (!g.paused && !g.misses && !g.pending && g.token)
                data .= Chr(10) name " " g.token " " g.tab " " g.revision " " g.x " " g.y " " g.w " " g.h " " g.cols " " g.rows
    InputPublish(control "\state", data)
}

InputPoll()
{
    local
    global control, game, focusGeneration, sending, inputSession, inputActions, invEnabled
    static lastRequest := 0
    If !FileExist(control "\alive")
        Return
    If sending
        Return
    If FileExist(control "\release")
    {
        FileRead, message, % control "\release"
        FileDelete, % control "\release"
        fields := StrSplit(message, " ")
        age := DllCall("GetTickCount64", "Int64") - fields[1]
        If (invEnabled && InStr(inputActions, ",recover,") && age >= 0 && age <= 160 && fields.Length() = 4 && fields[2] = game
            && InventoryFocused() && fields[3] = focusGeneration && InventoryServiceReady()
            && !InputMouseBusy() && fields[4] && fields[4] = InputMask())
        {
            release := InventoryModifierKeys()
            If (release && InputMask() = fields[4] && InventoryFocused() && !InputMouseBusy())
            {
                SendEvent, % "{Blind}" release
                LinuxObserve(14)
            }
        }
    }
    If !FileExist(control "\offer")
        Return
    FileRead, message, % control "\offer"
    FileDelete, % control "\offer"
    fields := StrSplit(message, " ")
    If (fields.Length() != 17 || fields[1] != inputSession || !RegExMatch(fields[2], "^\d+$")
        || fields[2] <= lastRequest)
        Return
    lastRequest := fields[2]
    req := InputRequest(fields)
    If IsObject(req)
        InventoryCopy(req)
    ; Failure is final. A stopped service must never trigger the legacy sender.
    If !req.replied
        InputPublish(control "\result", lastRequest " cancel")
}

InputRequest(f)
{
    local
    global game, session, focusGeneration, inputActions
    static sources := {alt:4, mouse4:8, mouse5:9}
    action := f[3], source := sources[action]
    If !RegExMatch(action, "^(alt|mouse4|mouse5|inspect|price|price_alt|price_shift|price_both)$")
        Return
    route := source ? (source = 4 ? "alt" : "mouse") : (action = "inspect" ? action : "price")
    tick := DllCall("GetTickCount64", "Int64")
    If (!InStr(inputActions, "," route ",") || !InventoryFocused() || game != f[5] || focusGeneration != f[6]
        || tick < f[4] || tick - f[4] > 175 || InputMask() || InventoryLeftHeld())
        Return
    If (f[11] != "none")
    {
        req := InventoryRequest(session, source ? source : 4)
        If (!IsObject(req) || req.key != f[11] || req.grid.token != f[12] || req.tab != f[13]
            || req.revision != f[14] || req.col != f[15] || req.row != f[16])
            Return
    }
    Else
    {
        If source || InventoryInside()
            Return
        req := {hwnd: game, focus: focusGeneration, start: tick, free: 1, x: f[9], y: f[10]}
    }
    req.number := f[2], req.action := action, req.source := source
    req.offered := f[4], req.external := !source
    req.requested := tick - f[17]
    If source
        LinuxObserve(source)
    Return req
}

InputConfirm(req)
{
    local
    global control
    If !InputPublish(control "\check", req.number)
        Return 0
    start := DllCall("GetTickCount64", "Int64")
    Loop
    {
        If FileExist(control "\ok")
        {
            FileRead, approval, % control "\ok"
            FileDelete, % control "\ok"
            If (approval = req.number)
                Return FileExist(control "\alive") && DllCall("GetTickCount64", "Int64") - req.offered <= 250
        }
        If (DllCall("GetTickCount64", "Int64") - start >= 100)
            Return 0
        Sleep, 5
    }
}

InputResult(req, data)
{
    global control
    If req.number
        req.replied := InputPublish(control "\result", req.number " " data)
}

InputExternal(req)
{
    local
    seq := DllCall("GetClipboardSequenceNumber")
    If !InventorySendCopy(req)
        Return
    start := DllCall("GetTickCount64", "Int64")
    While (DllCall("GetClipboardSequenceNumber") = seq && DllCall("GetTickCount64", "Int64") - start < 220)
        Sleep, 10
    If !InventoryCurrent(req, 800)
        Return
    current := DllCall("GetClipboardSequenceNumber")
    If (current = seq)
        Return InputResult(req, "empty")
    item := StrReplace(Clipboard, Chr(13))
    If (DllCall("GetClipboardSequenceNumber") != current || !InventoryCurrent(req, 800)
        || !RegExMatch(item, "^Item Class: [^\n]+\nRarity: [^\n]+\n"))
        Return
    ; The private Exchange response is consumed once, never written to diagnostics.
    InputResult(req, req.action = "inspect" ? current : item)
}
