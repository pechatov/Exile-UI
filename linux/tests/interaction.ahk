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
Gui, Show, w160 h100, Interaction test
WinWaitActive, ahk_id %game%,, 3
If ErrorLevel
    ExitApp, 3
OnMessage(0x201, "TestClick")
OnMessage(0x202, "TestClick")
invEnabled := 1, armed := 0, grids := {}, session := "", sending := 0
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
}
Catch e
{
    FileAppend, % "FAIL " e.Message " line " e.Line " " e.What " extra " e.Extra Chr(10), *
    ExitApp, 1
}
Finally
{
    SendEvent, {Blind}{LShift up}{LControl up}
}
FileAppend, interaction tests OK, *
ExitApp, 0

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
        clicks .= GetKeyState("Shift") ? "attack" : GetKeyState("Ctrl") ? "ctrl" : "interact"
    Else
        clicks .= "-up"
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
