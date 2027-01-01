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
savedClipboard := ClipboardAll
SetTimer, Answer, 10
Try
{
    armed := 1
    response := "busy"
    SendEvent, {Blind}{LShift down}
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
        AssertCtrlClick("link", "preserve held " alt)
        response := "idle"
        Tick(1)
        AssertCtrlClick("link", "one idle reply for " alt)
        Tick(1)
        AssertCtrlClick("ctrl", "release stale " alt)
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

AssertCopy(held)
{
    global game, sending
    expected := "item " A_TickCount
    ControlSetText, Edit1, %expected%, ahk_id %game%
    ControlFocus, Edit1, ahk_id %game%
    ; Select the whole field. A bare C would replace the selection.
    SendMessage, 0xB1, 0, -1, Edit1, ahk_id %game%
    If !InventorySendCopy()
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
