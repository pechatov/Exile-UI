; A single delayed frame per manual click. Only the matching grid leaves Wine.
#IfWinActive ahk_group poe_window
~LButton Up::LinuxLeftButtonUp()
SC03E::LinuxFavoursRequest()
#IfWinActive

LinuxLeftButtonUp()
{
    If LinuxStashHeader()
        SetTimer, LinuxStashSwitch, -220
    LinuxFavoursRequest()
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

LinuxFavoursRequest()
{
    If !LinuxFavoursGame()
        Return
    LinuxFavoursClose()
    SetTimer, LinuxFavoursCapture, -350
}

LinuxFavoursClose()
{
    global vars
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

LinuxFavoursTitleScreen(ox, oy)
{
    local
    static samples := [[922,268,0x210400],[1564,284,0x3a2a11],[1703,212,0x38130d]
        , [1165,204,0xffffbc],[1175,183,0xd5a049],[1275,207,0x152115]
        , [1290,227,0xffd375],[1305,220,0xfff797],[1330,189,0xfdd37b]
        , [1370,190,0xffffaf],[1211,206,0x152115],[1296,199,0x152115]]
    dc := DllCall("GetDC", "Ptr", 0, "Ptr")
    If !dc
        Return 0
    hits := 0, misses := 0
    For _, point in samples
    {
        ; GetPixel returns COLORREF (0x00BBGGRR); expected values are 0xRRGGBB.
        color := DllCall("GetPixel", "Ptr", dc, "Int", ox + point.1, "Int", oy + point.2, "UInt")
        expected := point.3
        If (color != 0xFFFFFFFF
         && Abs((color & 255) - ((expected >> 16) & 255)) <= 15
         && Abs(((color >> 8) & 255) - ((expected >> 8) & 255)) <= 15
         && Abs(((color >> 16) & 255) - (expected & 255)) <= 15)
            hits++
        Else If (++misses > 3)
            Break
    }
    DllCall("ReleaseDC", "Ptr", 0, "Ptr", dc)
    Return hits >= 9
}

LinuxFavoursCapture()
{
    local
    global vars, settings
    If !LinuxFavoursGame()
        Return
    EnvGet, spool, EXILE_UI_OCR
    If !FileExist(spool "\favours")
        Return
    ; Check the 12 title pixels before capturing the 843x703 grid so combat
    ; clicks never stall the main thread with a full GDI+ screen capture.
    If !LinuxFavoursTitleScreen(vars.client.x, vars.client.y)
        Return
    grid := Gdip_BitmapFromScreen((vars.client.x + 849) "|" (vars.client.y + 356) "|843|703")
    If !grid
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
    SetTimer, LinuxFavoursDraw, 130
}

LinuxFavoursDraw()
{
    local
    global vars
    path := vars.favours.path
    If !path || !FileExist(path ".bmp")
        Return
    Critical
    FileMove, % path ".bmp", % path ".view.bmp", 1
    If ErrorLevel
        Return
    old := "Favours" vars.favours.layer
    vars.favours.layer := !vars.favours.layer
    guiName := "Favours" vars.favours.layer
    Gui, %guiName%:New, -Caption -DPIScale +ToolWindow +AlwaysOnTop +E0x20 +LastFound
    Gui, %guiName%:Margin, 0, 0
    Gui, %guiName%:Color, 800080
    Gui, %guiName%:Add, Pic, x0 y0, % path ".view.bmp"
    WinSet, TransColor, 800080
    Gui, %guiName%:Show, % "NA x" (vars.client.x + 849) " y" (vars.client.y + 356)
    Gui, %old%:Destroy
    FileDelete, % path ".view.bmp"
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
