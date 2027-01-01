; Run in check.sh's disposable Wine prefix. Direct both mouse messages to
; the test window, never to whatever is under the desktop cursor.
#NoTrayIcon
SetBatchLines, -1
If !FileExist(A_ScriptDir "\interaction-test.tmp") || WinExist("ahk_class POEWindowClass")
    ExitApp, 2
spool := A_ScriptDir "\test-spool"
EnvSet, EXILE_UI_OCR, %spool%
folder := LinuxCaptureFolder()
FileCreateDir, %folder%
FileAppend,, % folder "\overlay"
Gui, New, +Hwndgame
Gui, Add, Edit, x5 y45 w140 h25
Gui, Show, w160 h100, Interaction test
WinWaitActive, ahk_id %game%,, 3
If ErrorLevel
    ExitApp, 3
OnMessage(0x201, "TestClick")
OnMessage(0x202, "TestClick")
invEnabled := 1, armed := 0, grids := {}, session := "", sending := 0
focusGeneration := 0, serial := 0
If !LinuxObserveInit("wine")
    Throw Exception("Observation mapping unavailable")
LinuxObserve(1)
savedClipboard := ClipboardAll
SetTimer, Answer, 10
Try
{
    g := {x: 180, y: 90, w: 600, h: 250, paused: 0, bitmap: ""}
    InventoryBadge("inventory", g)
    FileRead, info, % folder "\inventory.panel"
    If (info != g.viewHeader || !RegExMatch(info, "^\d+-\d+ 180 90 600 250$") || WinExist("Exile UI: Bag"))
        Throw Exception("invalid native badge " info)
    g.bitmap := spool "\1-2_3.bmp"
    InventoryShowFrame("inventory", g)
    FileRead, info, % folder "\inventory.panel"
    If (info != g.viewHeader " 1-2_3.bmp" || !WinActive("ahk_id " game))
        Throw Exception("invalid native frame " info)
    FileSetTime, 20000101000000, % g.view
    InventoryTouchPanels({inventory: g})
    FileGetTime, refreshed, % g.view
    If (SubStr(refreshed, 1, 4) != A_YYYY)
        Throw Exception("native panel expired " refreshed)
    InventoryHidePanel("inventory", g, 1)
    If (FileExist(folder "\inventory.panel") || g.buttons)
        Throw Exception("native panel still active")
    FileDelete, % folder "\overlay"
    If (InventoryServiceReady() || InventorySendCopy() || LinuxGameBitmap(0, 0, 2, 2))
        Throw Exception("copy or capture with stopped HDR overlay")
    FileAppend,, % folder "\overlay"
    CheckRequests()
    armed := 1
    response := "busy"
    SendEvent, {Blind}{LShift down}
    LinuxObserve(1)
    Tick(2)
    AssertClick("attack", "preserve held Shift")
    InventoryClear("panels closed")
    Tick(2)
    AssertClick("attack", "closing the bag does not release held Shift")
    response := "idle"
    Tick(1)
    AssertClick("attack", "one idle reply is insufficient")
    response := "timeout"
    Tick(1)
    response := "idle"
    Tick(1)
    AssertClick("attack", "expired reply breaks the sequence")
    Tick(1)
    AssertClick("interact", "restore ordinary click outside the bag")
    SendEvent, {Blind}{LControl down}
    sending := 1
    Tick(2)
    AssertClick("ctrl", "preserve copy shortcut")
    sending := 0
    Tick(2)
    AssertClick("interact", "release stale Ctrl")
    AssertCopy(0)
    SendEvent, {Blind}{LControl down}
    AssertCopy(1)
    SendEvent, {Blind}{LControl up}
    For _, alt in ["LAlt", "RAlt"]
    {
        response := "busy"
        SendEvent, % "{Blind}{" alt " down}"
        Tick(2)
        LinuxObserve(2)
        AssertCtrlClick("link", "preserve held " alt)
        response := "idle"
        Tick(1)
        AssertCtrlClick("link", "one idle reply for " alt)
        Tick(1)
        AssertCtrlClick("ctrl", "release stale " alt)
        LinuxObserve(3)
        ; Change focus between press and release. No recovery in another window.
        SendEvent, % "{Blind}{" alt " down}"
        Gui, New, +Hwndother
        Gui, Show, w90 h60, Focus test
        WinWaitActive, ahk_id %other%,, 2
        If ErrorLevel
            Throw Exception("focus did not move")
        LinuxObserve(1)
        Tick(2)
        If (!WinActive("ahk_id " other) || InventorySendCopy())
            Throw Exception("foreign window received input")
        SendEvent, % "{Blind}{" alt " up}"
        Gui, Destroy
        WinActivate, ahk_id %game%
        WinWaitActive, ahk_id %game%,, 2
        If ErrorLevel
            Throw Exception("focus did not return")
        LinuxObserve(1)
        AssertCtrlClick("ctrl", "ctrl after focus loss " alt)
    }
    ; Repeat both release orders in this window only. A stuck modifier changes
    ; the meaning of the very next click, even if the previous click worked.
    Loop, 100
    {
        For _, shiftFirst in [0, 1]
        {
            clicks := ""
            SendEvent, {Blind}{LShift down}
            ControlClick, x20 y20, ahk_id %game%,, Left, 1, NA Pos D
            Sleep, 20
            If shiftFirst
                SendEvent, {Blind}{LShift up}
            ControlClick, x20 y20, ahk_id %game%,, Left, 1, NA Pos U
            Sleep, 20
            If !shiftFirst
                SendEvent, {Blind}{LShift up}
            If (clicks != "attack-up")
                Throw Exception("shift release order " shiftFirst " got " clicks)
            AssertClick("interact", "after Shift")
        }
        AssertCtrlClick("ctrl", "before Alt")
        SendEvent, {Blind}{LAlt down}{LAlt up}
        AssertCopy(0)
        AssertClick("interact", "after copy")
    }
}
Catch e
{
    FileAppend, % "FAIL " e.Message " line " e.Line " " e.What " extra " e.Extra Chr(10), *
    ExitApp, 1
}
Finally
{
    SendEvent, {Blind}{LShift up}{LControl up}{LAlt up}{RAlt up}
    Clipboard := savedClipboard
}
FileAppend, interaction tests OK, *
ExitApp, 0

CheckRequests()
{
    global game, session, spool, grids, armed, folder, serial
    MouseGetPos, mx, my
    g := {x: mx-10, y: my-10, w: 60, h: 60, cols: 2, rows: 2, tab: 0, revision: 0
        , paused: 0, misses: 0, queue: [], view: folder "\inventory.panel", viewHeader: "1-2 0 0 60 60"}
    session := spool "\1-2", grids := {inventory: g}, armed := 1
    req := InventoryRequest(session, 4)
    If (!InventoryCurrent(req, 250) || IsObject(InventoryRequest(session, 99)))
        Throw Exception("invalid initial copy request")
    AssertCopy(0, req)
    For _, prop in ["tab", "revision", "paused", "misses", "x"]
    {
        req := InventoryRequest(session, 4)
        old := g[prop], g[prop] := old + (prop = "x" ? -30 : 1)
        If InventorySendCopy(req)
            Throw Exception("copied after change to " prop)
        g[prop] := old
        If InventoryCurrent(req, 250)
            Throw Exception("revived cancelled request " prop)
    }
    req := InventoryRequest(session, 4)
    req.start -= 300
    If InventorySendCopy(req)
        Throw Exception("expired copy sent")
    req := InventoryRequest(session, 4)
    grids.inventory := g.Clone()
    If InventorySendCopy(req)
        Throw Exception("reopened panel accepted a previous request")
    grids.inventory := g
    req := InventoryRequest(session, 4)
    Gui, New, +Hwndother
    Gui, Show, w80 h60, Request focus test
    WinWaitActive, ahk_id %other%,, 2
    If (ErrorLevel || InventoryFocused())
        Throw Exception("no focus loss")
    Gui, Destroy
    WinActivate, ahk_id %game%
    WinWaitActive, ahk_id %game%,, 2
    If (ErrorLevel || InventorySendCopy(req))
        Throw Exception("old request survived focus return")
    ; A second command arriving while the first waits for the clipboard
    ; must neither send C nor supply text for that first command.
    SetTimer, CompetingCopy, -40
    InventoryCopy(InventoryRequest(session, 10))
    If (serial || g.queue.Length())
        Throw Exception("competing copy changed the queue")
    SetTimer, DeliverItem, -40
    InventoryCopy(InventoryRequest(session, 10))
    SetTimer, InventoryPollFrames, Off
    If (serial != 1 || g.queue.Length() != 1)
        Throw Exception("single manual copy did not produce one job")
    job := g.queue[1].file
    FileAppend,, % job ".bmp"
    g.revision += 1
    InventoryPollFrames()
    If (g.bitmap || FileExist(job ".bmp"))
        Throw Exception("old frame reached a replacement item")
    SetTimer, DeliverItem, -40
    InventoryCopy(InventoryRequest(session, 10))
    SetTimer, InventoryPollFrames, Off
    job := g.queue[1].file
    FileAppend,, % job ".bmp"
    InventoryPollFrames()
    If (g.bitmap != job ".bmp" || !FileExist(g.view))
        Throw Exception("fresh result did not reach overlay")
    InventoryClear()
}

CompetingCopy:
    InventoryCopy(InventoryRequest(session, 10))
DeliverItem:
    Clipboard := "Item Class: Rings" Chr(10) "Rarity: Rare" Chr(10) "Example " A_TickCount
Return

AssertCopy(held, req := "")
{
    global game, sending
    expected := "item " A_TickCount
    ControlSetText, Edit1, %expected%, ahk_id %game%
    ControlFocus, Edit1, ahk_id %game%
    ; Select the whole field. A bare C would replace the selection.
    SendMessage, 0xB1, 0, -1, Edit1, ahk_id %game%
    If !InventorySendCopy(req)
        Throw Exception("copy cancelled")
    Sleep, 80
    ControlGetText, actual, Edit1, ahk_id %game%
    If (Clipboard != expected || actual != expected || !!InventoryCtrlDown() != held || sending)
        Throw Exception("Ctrl+C failed with prior Ctrl state " held ", field " actual)
}

Answer:
    If (response = "timeout")
        Return
    Loop, Files, % folder "\*-modifiers.grab"
        FileMove, % A_LoopFileFullPath, % StrReplace(A_LoopFileFullPath, ".grab", "." response)
Return

Tick(count)
{
    Loop, %count%
    {
        Sleep, 110
        Gosub, InventoryWatch
    }
}

TestClick(wParam, lParam, message)
{
    global clicks
    If (message = 0x201)
        clicks .= GetKeyState("Shift") ? "attack" : !GetKeyState("Ctrl") ? "interact"
            : GetKeyState("Alt") ? "link" : "ctrl"
    Else
        clicks .= "-up"
}

AssertCtrlClick(expected, reason)
{
    SendEvent, {Blind}{LControl down}
    AssertClick(expected, reason)
    SendEvent, {Blind}{LControl up}
}

AssertClick(expected, reason)
{
    global game, clicks
    clicks := ""
    ControlClick, x20 y20, ahk_id %game%,, Left, 1, NA Pos
    Sleep, 40
    If (clicks != expected "-up")
        Throw Exception(reason " got " clicks)
}

#Include %A_ScriptDir%\linux-inventory.ahk
