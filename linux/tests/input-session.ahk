; Run only inside the isolated Xvfb fixture. The only copy target is our edit.
#NoTrayIcon
SetBatchLines, -1
CoordMode, Mouse, Screen
If !FileExist(A_ScriptDir "\input-test.tmp") || WinExist("ahk_class POEWindowClass")
    ExitApp, 2
EnvGet, inputSession, EXILE_UI_SESSION
EnvGet, inputActions, EXILE_UI_ACTIONS
inputActions := "," inputActions ",", managed := 1
spool := A_ScriptDir "\control-test", control := spool "\control"
EnvSet, EXILE_UI_OCR, %spool%
Gui, New, -Caption +Hwndgame
Gui, Add, Edit, w700 h300 x0 y0 Multi, % "Item Class: Rings" Chr(13) Chr(10) "Rarity: Rare" Chr(13) Chr(10) "Test Item"
Gui, Show, x0 y0 w800 h450, Path of Exile 2
WinWaitActive, ahk_id %game%,, 5
If ErrorLevel
    ExitApp, 3
ControlFocus, Edit1, ahk_id %game%
SendMessage, 0xB1, 0, -1, Edit1, ahk_id %game%
armed := 1, sending := 0, invEnabled := 1, focusGeneration := 0, serial := 0
session := spool "\77-88"
g := {x: 60, y: 60, w: 600, h: 250, cols: 12, rows: 5, token: "22-33", revision: 0
    , tab: 0, misses: 0, paused: 0, queue: []}
grids := {inventory: g}
OnExit("InventoryReleaseCopy")
InventoryHotkeys(0, 0, 0)
SetTimer, InputState, 50
SetTimer, InputPoll, 10
SetTimer, TestFinish, 20
SetKeyDelay, 12, 45
Return

TestFinish:
    If FileExist(control "\stop")
    {
        ControlGetText, actual, Edit1, ahk_id %game%
        If (InputMask() || sending || !InStr(actual, "Test Item"))
            ExitApp, 4
        FileAppend, session adapter OK, *
        ExitApp, 0
    }
Return
#Include %A_ScriptDir%\linux-inventory.ahk
