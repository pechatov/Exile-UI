#NoEnv
#NoTrayIcon
#SingleInstance Force
#Requires AutoHotkey >=1.1.36 <2 64-bit
SetBatchLines, -1
EnvGet, root, EXILE_UI_DATA
EnvGet, game, EXILE_UI_GAME
EnvGet, arguments, EXILE_UI_GAME_ARGS
root := StrReplace(root, "\\", "\")
SplitPath, game,, gameDir
SetWorkingDir, %gameDir%
Run, % """" game """ " arguments, %gameDir%, UseErrorLevel, gamePID
If ErrorLevel
    ExitApp, 1
started := A_TickCount
Loop
{
    If WinExist("ahk_class POEWindowClass")
        Break
    Process, Exist, %gamePID%
    If !ErrorLevel
        ExitApp, 3
    If (A_TickCount - started > 180000)
        ExitApp, 2
    Sleep, 250
}
WinGet, gamePID, PID, ahk_class POEWindowClass
; The first window may still be a splash screen. Wait for the game client to
; have its final size and process messages without forcing it to the front.
Loop
{
    hwnd := WinActive("ahk_class POEWindowClass ahk_pid " gamePID)
    If (hwnd && !DllCall("IsIconic", "Ptr", hwnd))
    {
        VarSetCapacity(rect, 16, 0)
        If (DllCall("GetClientRect", "Ptr", hwnd, "Ptr", &rect)
            && NumGet(rect, 8, "Int") = 3440 && NumGet(rect, 12, "Int") = 1440)
        {
            SendMessage, 0, 0, 0,, ahk_id %hwnd%,,,, 250
            If (ErrorLevel != "FAIL" && WinActive("ahk_id " hwnd))
                Break
        }
    }
    Process, Exist, %gamePID%
    If !ErrorLevel
        ExitApp
    Sleep, 150
}
Run, % """" A_AhkPath """ /ErrorStdOut """ root "\app\Exile UI.ahk""", % root "\app", UseErrorLevel, overlayPID
If !ErrorLevel && FileExist(root "\integration\watch-overlay.ahk")
    Run, % """" A_AhkPath """ /ErrorStdOut """ root "\integration\watch-overlay.ahk""", % root "\app", UseErrorLevel
If FileExist(root "\integration\linux-inventory.ahk")
    Run, % """" A_AhkPath """ /ErrorStdOut """ root "\integration\linux-inventory.ahk""", % root "\app", UseErrorLevel
; Block on the OS process handle instead of AHK's polling Process, WaitClose,
; avoiding continuous wineserver snapshot locks during gameplay.
hGame := DllCall("OpenProcess", "UInt", 0x00100000, "Int", 0, "UInt", gamePID, "Ptr")
If hGame
{
    Loop
    {
        wait := DllCall("WaitForSingleObject", "Ptr", hGame, "UInt", 5000, "UInt")
        If (wait != 0x00000102)  ; WAIT_TIMEOUT
            Break
    }
    DllCall("CloseHandle", "Ptr", hGame)
}
Else
    Process, WaitClose, %gamePID%
DetectHiddenWindows, On
WinClose, % root "\app\Exile UI.ahk ahk_class AutoHotkey"
If overlayPID
{
    Process, WaitClose, %overlayPID%, 2
    If ErrorLevel
        Process, Close, %overlayPID%
}
; A partially initialized overlay can leave its secondary thread alive.
WinGet, scripts, List, ahk_class AutoHotkey
Loop, %scripts%
{
    hwnd := scripts%A_Index%
    WinGetTitle, title, ahk_id %hwnd%
    If InStr(title, root "\app\")
    {
        WinGet, childPID, PID, ahk_id %hwnd%
        WinClose, ahk_id %hwnd%
        Process, WaitClose, %childPID%, 2
        If ErrorLevel
            Process, Close, %childPID%
    }
}
ExitApp
