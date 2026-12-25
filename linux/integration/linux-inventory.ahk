#NoEnv
#NoTrayIcon
#SingleInstance Force
#Requires AutoHotkey >=1.1.36 <2 64-bit
#IfTimeout 100
#Include %A_ScriptDir%\..\app\data\External Functions.ahk
#Include %A_ScriptDir%\..\app\modules\profile-path.ahk
SetBatchLines, -1
CoordMode, Mouse, Screen
CoordMode, ToolTip, Screen
EnvGet, spool, EXILE_UI_OCR
dir := spool "\inventory\"
game := WinExist("ahk_class POEWindowClass")
If !game || !spool || !FileExist(spool)
    ExitApp
token := Gdip_Startup()
If !token
    ExitApp
armed := 0, session := "", last := 0, serial := 0, grids := {}, sending := 0
pendingOpen := "", pendingOx := 0, pendingOy := 0, pendingTries := 0
SetKeyDelay, 12, 45
InventoryHotkeys(0, 0, 0)
InventoryProfile()
SetTimer, InventoryProfile, 1000
SetTimer, InventoryWatch, 100
Return

#IfWinActive ahk_class POEWindowClass
~SC017::
F6::
    If !WinActive("ahk_id " game)
        Return
    InventoryClear()
    session := dir DllCall("GetCurrentProcessId") "-" A_TickCount
    SetTimer, InventoryCapture, % (A_ThisHotkey = "F6" ? -30 : -280)
Return
#IfWinActive

#If InventoryInside()
*XButton1::
*XButton2::
    button := SubStr(A_ThisHotkey, 2)
    InventoryTrace(button)
    InventoryCopy(session, 1)
    KeyWait, %button%, T2
Return

#If !sending && InventoryInside()
~$^SC02E::
    InventoryTrace("manual copy")
    InventoryCopy(session, 0)
    KeyWait, SC02E, T2
Return
#If

; Enable session/combat-key hooks only while an inventory/shop session is active.
InventoryHotkeys(sessionOn, armedOn, shopOn)
{
    local
    static sState := -1, aState := -1, tState := -1
    If (sessionOn != sState)
    {
        sState := sessionOn
        mode := sessionOn ? "On" : "Off"
        Hotkey, IfWinActive, ahk_class POEWindowClass
        Hotkey, ~*LButton, InventoryLeftClick, %mode%
        For _, key in ["~*Esc", "~*Space", "~*RButton", "~*SC011", "~*SC01E", "~*SC01F", "~*SC020"]
            Hotkey, %key%, InventoryClear, %mode%
        Hotkey, IfWinActive
    }
    If (armedOn != aState)
    {
        aState := armedOn
        mode := armedOn ? "On" : "Off"
        Hotkey, If, InventoryInside()
        Hotkey, *XButton1, %mode%
        Hotkey, *XButton2, %mode%
        Hotkey, If, !sending && InventoryInside()
        Hotkey, ~$^SC02E, %mode%
        Hotkey, If
    }
    If (shopOn != tState)
    {
        tState := shopOn
        mode := shopOn ? "On" : "Off"
        Hotkey, IfWinActive, ahk_class POEWindowClass
        Hotkey, ~*WheelUp, InventoryShopWheel, %mode%
        Hotkey, ~*WheelDown, InventoryShopWheel, %mode%
        Hotkey, ~*Left, InventoryTab, %mode%
        Hotkey, ~*Right, InventoryTab, %mode%
        Hotkey, IfWinActive
    }
}

InventoryProfile()
{
    local
    static lastConfig, lastEnabled
    config := Profiles_ActiveDir(A_ScriptDir "\..\app\ini 2") "\config.ini"
    IniRead, enabled, %config%, features, enable inventory, 1
    If (config = lastConfig && enabled = lastEnabled)
        Return
    InventoryClear()
    lastConfig := config, lastEnabled := enabled
    mode := enabled ? "On" : "Off"
    Hotkey, IfWinActive, ahk_class POEWindowClass
    Hotkey, F6, %mode%
    Hotkey, ~SC017, %mode%
    Hotkey, IfWinActive
}

InventoryLeftClick()
{
    global session, game
    If !session || !WinActive("ahk_id " game)
        Return
    If InventoryTabHit()
        InventoryTab()
    Else
        InventoryClear()
}

InventoryShopWheel()
{
    global armed, grids, game
    If !armed || !grids.HasKey("shop") || !WinActive("ahk_id " game)
        Return
    If (InventoryTabHit() || (GetKeyState("Ctrl", "P") && InventoryInside() = "shop"))
        InventoryTab()
}

InventoryWatch:
    If !WinExist("ahk_id " game) || !FileExist(spool)
        ExitApp
    If session && (!WinActive("ahk_id " game) || (armed && A_TickCount - last > 90000))
        InventoryClear()
Return

InventoryInside()
{
    global armed, game, grids
    If !armed || !WinActive("ahk_id " game)
        Return 0
    MouseGetPos, mx, my
    For key, g in grids
        If (mx >= g.x && mx < g.x + g.w && my >= g.y && my < g.y + g.h)
            Return key
    Return 0
}

InventoryTabHit()
{
    global grids, armed
    If !armed || !grids.HasKey("shop")
        Return 0
    MouseGetPos, mx, my
    g := grids.shop
    ; The coloured tabs sit between the Shop/Earnings selector and the grid.
    Return (mx >= g.x && mx < g.x + g.w && my >= g.y - 47 && my < g.y)
}

InventoryTab()
{
    global armed, grids, last, game
    If !armed || !grids.HasKey("shop") || !WinActive("ahk_id " game)
        Return
    g := grids.shop
    g.tab += 1
    g.pending := 1
    last := A_TickCount
    Gui, shop0:Destroy
    Gui, shop1:Destroy
    ; Coalesce rapid tab changes into a single capture after the game redraws.
    SetTimer, InventoryRefreshShop, -150
}

InventoryRefreshShop()
{
    global grids, game, session
    If (!session || !grids.HasKey("shop") || !WinActive("ahk_id " game))
        Return
    If GetKeyState("LButton", "P")
    {
        SetTimer, InventoryRefreshShop, -100
        Return
    }
    g := grids.shop
    WinGetPos, ox, oy, width, height, ahk_id %game%
    If (width != 3440 || height != 1440)
        Return InventoryClear()
    file := session "_tab" g.tab
    shot := Gdip_BitmapFromScreen(ox "|" oy "|885|1140")
    If (shot <= 0)
        Return InventoryClear()
    err := Gdip_SaveBitmapToFile(shot, file ".bmp")
    Gdip_DisposeImage(shot)
    If err
        Return InventoryClear()
    FileMove, % file ".bmp", % file ".job"
    If ErrorLevel
        Return InventoryClear()
    g.pending := 0
    InventoryTrace("shop tab " g.tab)
}

InventoryTrace(event)
{
    global spool
    FileAppend, % A_Now " " event Chr(10), % spool "\inventory.log"
}

InventoryClear()
{
    global session, armed, grids, pendingOpen, pendingTries
    SetTimer, InventoryCapture, Off
    SetTimer, InventoryPollReady, Off
    SetTimer, InventoryRefreshShop, Off
    pendingOpen := "", pendingTries := 0
    InventoryHotkeys(0, 0, 0)
    If armed
        InventoryTrace("reset " A_ThisHotkey)
    armed := 0
    If session
        FileAppend, % "close", % session "_close.job"
    session := ""
    For key, g in grids
    {
        Gui, %key%0:Destroy
        Gui, %key%1:Destroy
        Gui, %key%Badge:Destroy
    }
    grids := {}
}

InventoryCapture()
{
    global session, game, pendingOpen, pendingOx, pendingOy, pendingTries
    id := session
    If (!id || !WinActive("ahk_id " game))
        Return
    WinGetPos, ox, oy, width, height, ahk_id %game%
    If (width != 3440 || height != 1440)
        Return InventoryClear()
    ; Capture only the two 885x1140 edge panels instead of the full 3440x1140 screen.
    leftShot := Gdip_BitmapFromScreen(ox "|" oy "|885|1140")
    rightShot := leftShot > 0 ? Gdip_BitmapFromScreen((ox + 2555) "|" oy "|885|1140") : 0
    If (leftShot <= 0 || rightShot <= 0)
    {
        If (leftShot > 0)
            Gdip_DisposeImage(leftShot)
        If (rightShot > 0)
            Gdip_DisposeImage(rightShot)
        Return InventoryClear()
    }
    bmp := Gdip_CreateBitmap(1770, 1140)
    graphics := Gdip_GraphicsFromImage(bmp)
    failed := Gdip_DrawImage(graphics, leftShot, 0, 0, 885, 1140, 0, 0, 885, 1140)
           || Gdip_DrawImage(graphics, rightShot, 885, 0, 885, 1140, 0, 0, 885, 1140)
    Gdip_DeleteGraphics(graphics)
    Gdip_DisposeImage(leftShot)
    Gdip_DisposeImage(rightShot)
    If failed
    {
        Gdip_DisposeImage(bmp)
        Return InventoryClear()
    }
    file := id "_open"
    err := Gdip_SaveBitmapToFile(bmp, file ".bmp")
    Gdip_DisposeImage(bmp)
    If (id != session)
        Return
    If err
        Return InventoryClear()
    FileMove, % file ".bmp", % file ".job"
    pendingOpen := id, pendingOx := ox, pendingOy := oy, pendingTries := 0
    SetTimer, InventoryPollReady, 25
}

InventoryPollReady()
{
    global session, armed, game, grids, last, pendingOpen, pendingOx, pendingOy, pendingTries
    id := pendingOpen
    If (!id || id != session || !WinActive("ahk_id " game))
    {
        SetTimer, InventoryPollReady, Off
        pendingOpen := ""
        Return
    }
    file := id "_open"
    If FileExist(file ".ready")
    {
        SetTimer, InventoryPollReady, Off
        pendingOpen := ""
        FileRead, data, % file ".ready"
        FileDelete, % file ".ready"
        If (id != session || !WinActive("ahk_id " game))
            Return InventoryClear()
        For _, line in StrSplit(data, Chr(10), Chr(13))
        {
            fields := StrSplit(line, " "), key := fields[1]
            If (fields.Length() != 7 || !(key = "inventory" || key = "shop"))
                Return InventoryClear()
            g := {x: pendingOx + fields[2], y: pendingOy + fields[3], w: fields[4], h: fields[5]
                , cols: fields[6], rows: fields[7], layer: 0, tab: 0, pending: 0}
            grids[key] := g
            Gui, %key%Badge:New, -Caption -DPIScale +ToolWindow +AlwaysOnTop +E0x20
            Gui, %key%Badge:Color, 101318
            Gui, %key%Badge:Margin, 9, 4
            Gui, %key%Badge:Font, s11 cFFCE78 Bold, Arial
            Gui, %key%Badge:Add, Text,, M4/5   EVALUATE
            Gui, %key%Badge:Show, % "NA x" (g.x + g.w - 168) " y" (g.y + g.h + 17)
            InventoryTrace("armed " key)
        }
        armed := grids.Count(), last := A_TickCount
        InventoryHotkeys(1, 1, grids.HasKey("shop") ? 1 : 0)
        Return
    }
    If (++pendingTries >= 36)
    {
        SetTimer, InventoryPollReady, Off
        pendingOpen := ""
        If (id = session)
            InventoryClear()
    }
}

InventoryCopy(id, sendCopy)
{
    global sending, game, session, grids, last, serial
    If !(key := InventoryInside())
        Return
    MouseGetPos, mx, my
    g := grids[key]
    tab := g.tab
    col := Floor((mx - g.x) * g.cols / g.w)
    row := Floor((my - g.y) * g.rows / g.h)
    If (col < 0 || col >= g.cols || row < 0 || row >= g.rows)
        Return
    last := A_TickCount
    seq := DllCall("GetClipboardSequenceNumber")
    If sendCopy
    {
        pressedCtrl := !GetKeyState("Ctrl", "P")
        sending := 1
        Try
        {
            If pressedCtrl
                SendEvent, {Blind}{LControl down}
            SendEvent, {Blind}{SC02E down}
            Sleep, 35
            SendEvent, {Blind}{SC02E up}
        }
        Finally
        {
            If pressedCtrl
                SendEvent, {Blind}{LControl up}
            sending := 0
        }
    }
    Loop, 35
    {
        Sleep, 12
        If (DllCall("GetClipboardSequenceNumber") != seq)
            Break
    }
    If (session != id || !WinActive("ahk_id " game) || DllCall("GetClipboardSequenceNumber") = seq)
        Return InventoryTrace("no new item")
    item := StrReplace(Clipboard, Chr(13))
    If !RegExMatch(item, "^Item Class: [^\n]+\nRarity: [^\n]+\n")
        Return InventoryTrace("no English item text")
    item := RegExReplace(item, "ims)^Note:.*", "")
    ; Keep a quick copy on the new tab behind its screenshot in the worker queue.
    While (g.pending && session = id && tab = g.tab)
        Sleep, 12
    If (session != id || tab != g.tab || !WinActive("ahk_id " game))
        Return
    InventoryTrace("copied " key " " col "," row)
    file := id "_" (++serial)
    FileAppend, % key " " col " " row " " tab Chr(10) item, % file ".copy", UTF-8-RAW
    FileMove, % file ".copy", % file ".job"
    Loop, 65
    {
        Sleep, 12
        If (session != id || !WinActive("ahk_id " game))
            Return
        If !FileExist(file ".bmp")
            Continue
        If (tab != g.tab || session != id)
        {
            FileDelete, % file ".bmp"
            Return
        }
        old := key g.layer
        g.layer := !g.layer
        name := key g.layer
        Gui, %name%:New, -Caption -DPIScale +ToolWindow +AlwaysOnTop +E0x20 +LastFound
        Gui, %name%:Margin, 0, 0
        Gui, %name%:Color, 800080
        Gui, %name%:Add, Pic, x0 y0, % file ".bmp"
        WinSet, TransColor, 800080
        Gui, %name%:Show, % "NA x" g.x " y" g.y
        Gui, %old%:Destroy
        FileDelete, % file ".bmp"
        InventoryTrace("frame drawn")
        Return
    }
    If (session = id && tab = g.tab)
        InventoryClear()
}
