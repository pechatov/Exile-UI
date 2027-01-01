LinuxInventoryTrigger(isF6 := 0)
{
    local
    global vars, settings
    LinuxObserve(isF6 ? 26 : 28)
    If settings.features.inventory && WinActive("ahk_id " vars.hwnd.poe_client)
        LinuxInventoryPost(0x8002, isF6)
}

LinuxInventoryInHideout()
{
    global vars, settings
    Return vars.poe_version && vars.log.file_location && settings.features.inventory && settings.features.inventoryHideout
        && RegExMatch(vars.log.areaID, "i)^Hideout")
}

; Refresh the worker's permission to look for the bag only while the log is current.
LinuxInventorySync()
{
    local
    static previous := 0
    active := LinuxInventoryInHideout()
    If (active || previous)
        LinuxInventoryPost(0x8003, active)
    previous := active
}

LinuxInventoryPost(message, value)
{
    local
    static invHwnd := 0
    prevHidden := A_DetectHiddenWindows
    DetectHiddenWindows, On
    If (!invHwnd || !WinExist("ahk_id " invHwnd))
        invHwnd := WinExist("linux-inventory.ahk - AutoHotkey ahk_class AutoHotkey")
    If invHwnd
        PostMessage, %message%, %value%, 0,, ahk_id %invHwnd%
    DetectHiddenWindows, %prevHidden%
}

Settings_evaluation()
{
    local
    global vars, settings

    gui := vars.hwnd.settings.GUI_name, gap := vars.settings.spacing
    color := settings.general.cButtons, slop := settings.general.slop
    Gui_Label(gui, "Section x" vars.settings.x_anchor " y" vars.settings.ySelection " gSettings_evaluation2", " " Lang_Trans("global_enable") " ",, "hwnd.settings.enable", slop,,, color, settings.features.inventory)
    If !settings.features.inventory
        Return
    Gui_Label(gui, "ys gSettings_evaluation2", " " Lang_Trans("m_evaluation_auto") " ",, "hwnd.settings.autoHideout", slop,,, color, settings.features.inventoryHideout)
    If settings.features.inventoryHideout && !vars.log.file_location
        Gui, %gui%: Add, Text, % "Section xs y+" gap " cFF8000 BackgroundTrans", % Lang_Trans("m_evaluation_log")
    For _, key in ["keys", "refresh", "prices"]
        Gui, %gui%: Add, Text, % "Section xs y+" gap " BackgroundTrans", % Lang_Trans("m_evaluation_" key)
}

Settings_evaluation2(cHWND)
{
    local
    global vars, settings

    KeyWait, LButton
    If !LinuxEvaluationToggle(cHWND)
        Return LLK_ToolTip(Lang_Trans("m_profiles_error"), 3,,,, "Red")
    LinuxInventorySync()
    Settings_menu("evaluation")
}

LinuxEvaluationToggle(cHWND)
{
    local
    global vars, settings

    If (cHWND = vars.hwnd.settings.enable)
        feature := "inventory", key := "enable inventory"
    Else If (cHWND = vars.hwnd.settings.autoHideout)
        feature := "inventoryHideout", key := "inventory in hideout"
    Else Return
    IniWrite, % !settings.features[feature], % vars.iniDir "\config.ini", features, %key%
    If ErrorLevel
        Return 0
    settings.features[feature] := !settings.features[feature]
    Return 1
}
