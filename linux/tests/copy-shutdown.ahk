; Exercise the real OnExit handler in check-wine.sh's disposable prefix.
#NoTrayIcon
SetBatchLines, -1
If !FileExist(A_ScriptDir "\interaction-test.tmp") || WinExist("ahk_class POEWindowClass")
    ExitApp, 2
Gui, New, +Hwndgame
Gui, Show, w160 h100, Shutdown test
WinWaitActive, ahk_id %game%,, 3
If ErrorLevel
    ExitApp, 3
held := A_Args[1] = "held"
If held
    SendEvent, {Blind}{RControl down}
OnExit("InventoryReleaseCopy")
OnExit("CheckRelease")
SetTimer, StopCopy, 5
InventorySendCopy()
ExitApp, 4

StopCopy:
    If (sending && copyC && InventoryCtrlDown() && (DllCall("GetAsyncKeyState", "Int", 0x43, "Short") & 0x8000))
    {
        interrupted := 1
        ExitApp, 0
    }
Return

CheckRelease(reason, code)
{
    global held, interrupted, sending
    If (interrupted && !sending && !!InventoryCtrlDown() = held
        && !(DllCall("GetAsyncKeyState", "Int", 0x43, "Short") & 0x8000))
        FileAppend, shutdown OK, *
    If held
        SendEvent, {Blind}{RControl up}
    Return 0
}

#Include %A_ScriptDir%\linux-inventory.ahk
