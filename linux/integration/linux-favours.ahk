; Check the panel after a click. Only a matching grid goes to the price worker.
#IfWinActive ahk_group poe_window
SC03E::LinuxFavoursRequest(1)
~SC017::LinuxInventoryTrigger(0)
F6::LinuxInventoryTrigger(1)
#IfWinActive

; A global LButton hotkey makes Wine wait for AHK on every mouse movement.
; Favours and stash tabs only need one notification when a click ends.
LinuxWatchClick()
{
    local
    pressed := DllCall("GetAsyncKeyState", "Int", 0x01, "Short") & 0x8000
    If !LinuxClickReleased(pressed, WinActive("ahk_group poe_window"))
        Return
    If GetKeyState("Ctrl") || GetKeyState("Alt") || GetKeyState("Shift") || GetKeyState("LWin") || GetKeyState("RWin")
        Return
    If LinuxStashHeader()
        SetTimer, LinuxStashSwitch, -220
    LinuxFavoursRequest()
}

LinuxClickReleased(pressed, focused)
{
    static held := 0, armed := 0
    If (pressed && !held)
        armed := !!focused
    If !focused
        armed := 0
    released := held && !pressed && armed
    held := pressed
    Return released
}

LinuxFavoursGame()
{
    global vars, settings
    Return settings.features.favours && vars.poe_version && vars.client.w = 3440 && vars.client.h = 1440 && WinActive("ahk_id " vars.hwnd.poe_client)
}

LinuxFavoursHotkeys(state)
{
    local
    static active := 0
    If (state = active)
        Return
    active := state
    mode := state ? "On" : "Off"
    Hotkey, IfWinActive, ahk_group poe_window
    Hotkey, ~*^SC02E, LinuxFavoursCopy, %mode%
    Hotkey, ~Space Up, LinuxFavoursClose, %mode%
    Hotkey, ~SC017 Up, LinuxFavoursClose, %mode%
    Hotkey, IfWinActive
}

LinuxFavoursBitmap(region, ox, oy, x, y, w, h)
{
    Return LinuxGameBitmap(ox + x, oy + y, w, h, region)
}

LinuxFavoursDeferBorder(bmp)
{
    local
    hits := 0
    For _, y in [440,555,707,825,940]
    {
        color := Gdip_GetPixel(bmp, 0, y - 440)
        If (((color >> 16) & 255) >= 130 && ((color >> 8) & 255) < 60 && (color & 255) < 90)
            hits++
    }
    Return hits >= 3
}

LinuxFavoursAction(x, y)
{
    If (x >= 1540 && x < 1636 && y >= 248 && y < 344)
        Return "toggle"
    If (x >= 1095 && x < 1456 && y >= 1148 && y < 1208)
        Return "confirm"
    If (x >= 849 && x < 1692 && y >= 356 && y < 1059)
        Return "grid"
    Return "scan"
}

LinuxFavoursDeferScreen()
{
    local
    global vars
    ; A tooltip can hide the title when selecting an item. Check the red
    ; border just outside the grid, away from the price labels.
    bmp := LinuxFavoursBitmap("defer", vars.client.x, vars.client.y, 1695, 440, 1, 501)
    If (bmp <= 0)
        Return 0
    keep := LinuxFavoursDeferBorder(bmp)
    Gdip_DisposeImage(bmp)
    Return keep
}

LinuxFavoursRequest(immediate := 0)
{
    local
    global vars
    If !LinuxFavoursGame()
        Return
    If immediate
        LinuxObserve(24)
    action := "rescan"
    If !immediate
    {
        MouseGetPos, x, y
        action := LinuxFavoursAction(x - vars.client.x, y - vars.client.y)
        If (action = "grid" && vars.favours.path && LinuxFavoursDeferScreen())
            Return
    }
    LinuxFavoursQueue(action, immediate)
}

LinuxFavoursQueue(action, immediate := 0)
{
    local
    global vars
    ; Defer changes the markers on the same rewards. Keep the scan and
    ; any Ctrl+C corrections when confirming or cancelling the selection.
    If (action != "toggle" && action != "confirm" && action != "escape")
        LinuxFavoursClose()
    ; A real panel close on Escape should clear the overlay promptly.
    static retries := {confirm:9, toggle:4, rescan:4, escape:1, grid:0, scan:0}
    vars.favoursPending := {action:action, retries:retries[action], recover:retries[action] > 0}
    SetTimer, LinuxFavoursCapture, % immediate ? -10 : -250
}

LinuxFavoursClose()
{
    global vars
    vars.favoursPending := ""
    SetTimer, LinuxFavoursCapture, Off
    SetTimer, LinuxFavoursDraw, Off
    LinuxFavoursHotkeys(0)
    If vars.favours.path
    {
        FileDelete, % vars.favours.path ".scan"
        FileDelete, % vars.favours.path ".*"
        FileDelete, % vars.favours.path "-*.item"
        Gui, Favours0:Destroy
        Gui, Favours1:Destroy
        vars.favours := {}
    }
}

LinuxFavoursFooterScreen(ox, oy)
{
    local
    ; The metal edge below the grid stays visible under an item tooltip.
    static samples := [[1090,1070,0x605146],[1162,1071,0x756559],[1230,1071,0x948274]
        , [1292,1070,0x7b6c63],[1363,1073,0x796b5f],[1425,1071,0x987a65]]
    bmp := LinuxFavoursBitmap("footer", ox, oy, 1090, 1070, 336, 4)
    If (bmp <= 0)
        Return 0
    hits := 0
    For _, point in samples
        hits += LinuxFavoursColorMatches(Gdip_GetPixel(bmp, point.1 - 1090, point.2 - 1070), point.3)
    Gdip_DisposeImage(bmp)
    Return hits >= 5
}

LinuxFavoursTitleScreen(ox, oy)
{
    local
    bmp := LinuxFavoursBitmap("title", ox, oy, 920, 180, 788, 108)
    If (bmp <= 0)
        Return 0
    visible := LinuxFavoursTitleMatches(bmp)
    Gdip_DisposeImage(bmp)
    Return visible
}

LinuxFavoursTitleMatches(bmp)
{
    local
    ; Compare the bright and dim titles independently in one capture.
    static samples := [[922,268,0x210400,0x111111],[1564,284,0x3a2a11,0x3a0906],[1703,212,0x38130d,0x532f1e]
        , [1165,204,0xffffbc,0xc5af73],[1175,183,0xd5a049,0x836029],[1275,198,0x152115,0x152115]
        , [1290,227,0xffd375,0xa3874f],[1305,220,0xfff797,0xbea164],[1330,189,0xfdd37b,0xa4894e]
        , [1370,190,0xffffaf,0xbea468],[1215,201,0x152115,0x152115],[1296,199,0x152115,0x152115]]
    bright := dim := 0
    For i, point in samples
    {
        color := Gdip_GetPixel(bmp, point.1 - 920, point.2 - 180)
        bright += LinuxFavoursColorMatches(color, point.3)
        dim += LinuxFavoursColorMatches(color, point.4)
        If (bright >= 9 || dim >= 9)
            Return 1
        If (i - bright > 3 && i - dim > 3)
            Return 0
    }
    Return 0
}

LinuxFavoursColorMatches(color, expected)
{
    Return Abs(((color >> 16) & 255) - ((expected >> 16) & 255)) <= 15
        && Abs(((color >> 8) & 255) - ((expected >> 8) & 255)) <= 15
        && Abs((color & 255) - (expected & 255)) <= 15
}

LinuxFavoursReady(job)
{
    local
    global vars
    If GetKeyState("LButton", "P") || GetKeyState("RButton", "P")
     || GetKeyState("SC011", "P") || GetKeyState("SC01E", "P")
     || GetKeyState("SC01F", "P") || GetKeyState("SC020", "P")
        Return 0
    If !LinuxFavoursTitleScreen(vars.client.x, vars.client.y)
     && !(job.recover && LinuxFavoursFooterScreen(vars.client.x, vars.client.y))
        Return 0
    ; Give the red border time to disappear before restoring the panel.
    Return job.action != "confirm" || !job.retries || !LinuxFavoursDeferScreen()
}

LinuxFavoursCapture()
{
    local
    global vars, settings
    job := vars.favoursPending
    If !IsObject(job)
        Return
    ready := LinuxFavoursGame() && LinuxFavoursReady(job)
    If (job != vars.favoursPending)
        Return
    If !ready
    {
        If (job.retries > 0)
        {
            job.retries--
            SetTimer, LinuxFavoursCapture, -180
        }
        Else
            LinuxFavoursClose()
        Return
    }
    If vars.favours.path
    {
        vars.favoursPending := ""
        If FileExist(vars.favours.path ".scan")
            LinuxFavoursDraw(1)
        Else
            LinuxFavoursQueue("rescan")
        Return
    }
    EnvGet, spool, EXILE_UI_OCR
    If !FileExist(spool "\favours")
        Return
    grid := LinuxFavoursBitmap("grid", vars.client.x, vars.client.y, 849, 356, 843, 703)
    If (job != vars.favoursPending)
    {
        If (grid > 0)
            Gdip_DisposeImage(grid)
        Return
    }
    vars.favoursPending := ""
    If (grid <= 0)
        Return
    path := spool "\favours\" DllCall("GetCurrentProcessId") "-" A_TickCount
    result := Gdip_SaveBitmapToFile(grid, path ".png")
    Gdip_DisposeImage(grid)
    If result
        Return
    league := vars.leagues[settings.general.league.1].trade[settings.general.league.3]
    FileDelete, % spool "\favours\*.scan"
    FileAppend, % league, % path ".league", UTF-8-RAW
    FileMove, % path ".league", % path ".scan"
    vars.favours := {path:path, layer:0}
    LinuxFavoursHotkeys(1)
    SetTimer, LinuxFavoursDraw, 40
}

LinuxFavoursDraw(restore := 0)
{
    local
    global vars
    path := vars.favours.path
    If !path
        Return
    ; Keep the last rendered bitmap until Close so a toggle can recreate
    ; a lost Wine window without scanning the dimmed icons again.
    If FileExist(path ".bmp")
    {
        FileMove, % path ".bmp", % path ".view.bmp", 1
        If ErrorLevel
            Return
    }
    Else If !restore || !FileExist(path ".view.bmp")
        Return
    ; Gamescope reads the same atomic .view.bmp without a second Wine window.
    EnvGet, spool, EXILE_UI_OCR
    If FileExist(spool "\favours\wayland")
        Return
    old := "Favours" vars.favours.layer
    vars.favours.layer := !vars.favours.layer
    guiName := "Favours" vars.favours.layer
    Gui, %guiName%:New, -Caption -DPIScale +ToolWindow +AlwaysOnTop +E0x20 +E0x08000000 +LastFound
    Gui, %guiName%:Margin, 0, 0
    Gui, %guiName%:Color, 800080
    Gui, %guiName%:Add, Pic, x0 y0, % path ".view.bmp"
    WinSet, TransColor, 800080
    Gui, %guiName%:Show, % "NA x" (vars.client.x + 849) " y" (vars.client.y + 356)
    Gui, %old%:Destroy
}

LinuxFavoursCopy()
{
    local
    global vars
    path := vars.favours.path
    If !LinuxFavoursGame() || !path
        Return
    MouseGetPos, x, y
    col := Floor((x - vars.client.x - 849)/70.25), row := Floor((y - vars.client.y - 356)/70.25)
    If (col < 0 || col >= 12 || row < 0 || row >= 10)
        Return
    seq := DllCall("GetClipboardSequenceNumber")
    Loop, 30
    {
        Sleep, 15
        If (DllCall("GetClipboardSequenceNumber") != seq)
            Break
    }
    If (DllCall("GetClipboardSequenceNumber") = seq || path != vars.favours.path)
        Return
    item := StrReplace(Clipboard, "`r")
    If !RegExMatch(item, "^Item Class: [^\n]+\nRarity: ([^\n]+)\n([^\n]+)\n([^\n]+)", fields)
        Return
    count := RegExMatch(item, "\nStack Size: ([0-9,]+)/", qty) ? StrReplace(qty1,",") : 1
    data := col " " row "`n" fields1 "`n" fields2 "`n" fields3 "`n" count
    file := path "-" A_TickCount
    FileAppend, % data, % file ".copy", UTF-8-RAW
    FileMove, % file ".copy", % file ".item"
}
