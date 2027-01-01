LinuxSettings()
{
    LinuxObserve(22)
    LLK_Log("Linux: opening settings")
    Settings_menu("general", 0, 0)
}

; Wait for physical key release, but break immediately if PoE loses focus
; or after maxMs so synthetic key-up events and hotkey states never deadlock.
LinuxKeyWait(key, maxMs := 10000)
{
    local
    If (key = "")
        Return
    start := A_TickCount
    While GetKeyState(key, "P") && WinActive("ahk_group poe_ahk_window") && (A_TickCount - start < maxMs)
        Sleep, 10
}

; Send Ctrl+C without releasing/re-pressing held Shift/Alt modifiers (which
; can leave modifiers stuck down in Wine when SendInput falls back to SendEvent).
LinuxCopyItem()
{
    local
    global linuxManaged, vars
    If linuxManaged
    {
        EnvGet, spool, EXILE_UI_OCR
        control := spool "\control"
        If (!FileExist(control "\alive") || !WinActive("ahk_id " vars.hwnd.poe_client))
            Return 0
        tick := DllCall("GetTickCount64", "Int64")
        id := DllCall("GetCurrentProcessId") "-" tick
        MouseGetPos, x, y
        path := control "\inspect", reply := control "\done-" id
        FileAppend, % id " " tick " " (vars.hwnd.poe_client + 0) " " x " " y, % path ".part", UTF-8-RAW
        If ErrorLevel
            Return 0
        FileMove, % path ".part", %path%, 1
        If ErrorLevel
            Return 0
        While (!FileExist(reply) && DllCall("GetTickCount64", "Int64") - tick < 650)
            Sleep, 10
        FileRead, result, %reply%
        FileDelete, %reply%
        Return WinActive("ahk_id " vars.hwnd.poe_client) && result = DllCall("GetClipboardSequenceNumber")
    }
    If !WinActive("ahk_id " vars.hwnd.poe_client)
        Return 0
    pressedCtrl := !GetKeyState("Ctrl", "P")
    Try
    {
        If pressedCtrl
            SendInput, {Blind}{LControl down}
        If (!WinActive("ahk_id " vars.hwnd.poe_client) || !(DllCall("GetAsyncKeyState", "Int", 17, "Short") & 0x8000))
            Return 0
        SendInput, {Blind}{SC02E down}
        Sleep, 20
        SendInput, {Blind}{SC02E up}
    }
    Finally
    {
        If pressedCtrl
            SendInput, {Blind}{LControl up}
    }
    Return 1
}

; Wine paints later-added background controls (disabled full progress bars in v1.65
; and Gui_BackgroundPanel SS_BITMAP Pic controls in v1.66+) above the labels/icons
; they decorate. Hide those overlapping backgrounds while preserving text, icons,
; real progress meters, and color swatches.
LinuxPaint()
{
    local
    global vars, linuxManaged
    static pid := DllCall("GetCurrentProcessId"), painted := {}
    LinuxCampaign()
    If linuxManaged
    {
        EnvGet, spool, EXILE_UI_OCR
        request := spool "\control\settings"
    }
    Else
        request := A_ScriptDir "\..\settings.request"
    If FileExist(request)
    {
        FileRead, tick, %request%
        FileDelete, %request%
        If (!linuxManaged || (DllCall("GetTickCount64", "Int64") - tick < 600 && WinActive("ahk_group poe_ahk_window")))
            LinuxSettings()
    }
    WinGet, windows, List, ahk_pid %pid%
    alive := {}
    Loop, %windows%
    {
        hwnd := windows%A_Index%, changed := 0, labels := [], pics := [], backgrounds := []
        alive[hwnd] := 1
        If (hwnd = vars.hwnd.iteminfo.main) || (hwnd = vars.hwnd.stash.main) || (hwnd = vars.hwnd.actdecoder.main)
            Continue
        WinGetPos,,, winW, winH, ahk_id %hwnd%
        WinGet, controls, ControlListHwnd, ahk_id %hwnd%
        sig := winW "," winH "," StrLen(controls)
        If (painted[hwnd] = sig)
            Continue
        Loop, Parse, controls, `n
        {
            control := A_LoopField
            If !DllCall("IsWindowVisible", "Ptr", control)
                Continue
            WinGetClass, class, ahk_id %control%
            ControlGetPos, x, y, w, h,, ahk_id %control%
            If (class = "Static")
            {
                WinGet, style, Style, ahk_id %control%
                ; SS_BITMAP (0x0E) = Pic control; other Static controls are text labels.
                If ((style & 0x1F) = 0x0E)
                    pics.Push({"hwnd": control, "x": x, "y": y, "w": w, "h": h})
                Else
                    labels.Push({"x": x, "y": y, "w": w, "h": h})
            }
            Else If (class = "msctls_progress32")
            {
                WinGet, style, Style, ahk_id %control%
                SendMessage, 0x408, 0, 0,, ahk_id %control%
                If (style & 0x08000000) && (ErrorLevel = 100)
                    backgrounds.Push({"hwnd": control, "x": x, "y": y, "w": w, "h": h})
            }
        }
        For index, bg in backgrounds
            For index2, label in labels
                If (bg.x < label.x + label.w && bg.x + bg.w > label.x
                 && bg.y < label.y + label.h && bg.y + bg.h > label.y)
                {
                    DllCall("ShowWindow", "Ptr", bg.hwnd, "Int", 0)
                    changed := 1
                    Break
                }
        ; Hide SS_BITMAP Pic backgrounds that cover text labels, earlier icon Pics,
        ; or the entire window (Gui_BackgroundPanel added last in v1.66+).
        For i, pic in pics
        {
            hide := 0
            If (winW > 0 && winH > 0 && pic.x <= 2 && pic.y <= 2 && pic.w >= winW - 4 && pic.h >= winH - 4 && (labels.Length() > 0 || pics.Length() > 1))
                hide := 1
            If !hide
                For _, label in labels
                    If (pic.x < label.x + label.w && pic.x + pic.w > label.x
                     && pic.y < label.y + label.h && pic.y + pic.h > label.y)
                    {
                        hide := 1
                        Break
                    }
            If !hide
                Loop, % i - 1
                {
                    prev := pics[A_Index]
                    If (pic.x <= prev.x + 2 && pic.y <= prev.y + 2
                     && pic.x + pic.w >= prev.x + prev.w - 2
                     && pic.y + pic.h >= prev.y + prev.h - 2)
                    {
                        hide := 1
                        Break
                    }
                }
            If hide
            {
                DllCall("ShowWindow", "Ptr", pic.hwnd, "Int", 0)
                changed := 1
            }
        }
        If changed
            WinSet, Redraw,, ahk_id %hwnd%
        painted[hwnd] := sig
    }
    stale := []
    For hwnd in painted
        If !alive.HasKey(hwnd)
            stale.Push(hwnd)
    For _, hwnd in stale
        painted.Delete(hwnd)
}

LinuxCampaign()
{
    local
    global vars, settings, db
    static previous, locked, tracking
    If !vars.poe_version || vars.general.gui_hide || vars.actdecoder.tab || vars.leveltracker.wait
        Return
    area := vars.log.areaID
    If !area || (area = previous) || !WinActive("ahk_id " vars.hwnd.poe_client)
        Return
    previous := area
    If !IsObject(db.leveltracker) && settings.features.leveltracker
        DB_Load("leveltracker")

    campaign := db.leveltracker.areaIDs.HasKey(area) && !RegExMatch(area, "i)^(g_endgame_town|g3_10)$")
    If settings.features.leveltracker && campaign
    {
        If !vars.leveltracker.guide.import.Count()
            Leveltracker_Load()
        If vars.leveltracker.guide.import.Count() && (!tracking || !vars.hwnd.leveltracker.main)
            Leveltracker_Progress("init")
        tracking := 1
    }
    Else If tracking
    {
        If vars.hwnd.leveltracker.main
            Leveltracker_Toggle("hide")
        tracking := 0
    }

    ; The native log loop updates pinned layouts when the zone changes.
    If settings.features.actdecoder && !locked && vars.actdecoder.zone_layouts.HasKey(area)
    {
        locked := 1, vars.actdecoder.layouts_lock := 1
        Actdecoder_ZoneLayouts(2)
    }
    If campaign
        LLK_Log("Campaign: " area " level=" vars.log.level " guide=" vars.leveltracker.guide.progress " next=" vars.leveltracker.guide.target_area " layouts=" vars.actdecoder.loaded.Count())
}

; Disable #If hotkeys belonging to inactive/disabled modules or closed overlays
; so WASD, skill, dodge, and mouse keys never trigger main-thread hook IPC in
; Wine during normal combat.
; Note: AHK v1 requires literal expressions in `Hotkey, If, <expr>`.
LinuxPruneHotkeys()
{
    local
    global vars, settings
    static prev := {}

    snip := vars.snipping_tool.GUI ? 1 : 0
    cheats := settings.features.cheatsheets ? 1 : 0
    level := settings.features.leveltracker ? 1 : 0
    actdec := settings.features.actdecoder ? 1 : 0
    betrayal := settings.features.betrayal ? 1 : 0
    sanctum := settings.features.sanctum ? 1 : 0
    tldr := settings.features.TLDR ? 1 : 0
    trigger := (settings.features.iteminfo && settings.iteminfo.trigger || settings.features.mapinfo && settings.mapinfo.trigger) ? 1 : 0
    exchange := settings.features.exchange ? 1 : 0
    lab := !vars.poe_version ? 1 : 0
    filler := settings.general.ClientFiller ? 1 : 0
    maploot := (settings.features.maptracker && settings.maptracker.loot) ? 1 : 0
    cfedit := (vars.cloneframes.editing || WinExist("LLK-UI: Clone-Frames Borders")) ? 1 : 0
    alarm := settings.qol.alarm ? 1 : 0
    lootfilter := (vars.hwnd.lootfilter.main && WinExist("ahk_id " vars.hwnd.lootfilter.main)) ? 1 : 0
    radial := (vars.hwnd.radial.main && WinExist("ahk_id " vars.hwnd.radial.main)) ? 1 : 0
    stash := (vars.hwnd.stash.main && WinExist("ahk_id " vars.hwnd.stash.main)) ? 1 : 0
    stash_picker := (vars.hwnd.stash_picker.main && WinExist("ahk_id " vars.hwnd.stash_picker.main)) ? 1 : 0
    mapinfo := (vars.hwnd.mapinfo.main && WinExist("ahk_id " vars.hwnd.mapinfo.main)) ? 1 : 0
    mapmods := (mapinfo || (vars.hwnd.settings.main && WinExist("ahk_id " vars.hwnd.settings.main))) ? 1 : 0
    iteminfo := ((vars.hwnd.iteminfo.main && WinExist("ahk_id " vars.hwnd.iteminfo.main)) || (vars.hwnd.iteminfo_markers.1 && WinExist("ahk_id " vars.hwnd.iteminfo_markers.1))) ? 1 : 0
    itemcmp := (settings.features.iteminfo && settings.iteminfo.compare) ? 1 : 0
    maptracker := (vars.hwnd.maptracker.main && vars.general.wMouse = vars.hwnd.maptracker.main && WinExist("ahk_id " vars.hwnd.maptracker.main)) ? 1 : 0
    notepad := ((vars.hwnd.notepad.main && WinExist("ahk_id " vars.hwnd.notepad.main)) || (IsObject(vars.hwnd.notepad_widgets) && vars.hwnd.notepad_widgets.Count())) ? 1 : 0
    searchctx := (vars.hwnd.searchstrings_context && WinExist("ahk_id " vars.hwnd.searchstrings_context)) ? 1 : 0
    omnictx := (vars.hwnd.omni_context.main && WinExist("ahk_id " vars.hwnd.omni_context.main)) ? 1 : 0
    async := (vars.hwnd.async.main && WinExist("ahk_id " vars.hwnd.async.main)) ? 1 : 0
    anoints := (vars.hwnd.anoints.main && WinExist("ahk_id " vars.hwnd.anoints.main)) ? 1 : 0
    statlas := (vars.hwnd.statlas.main && WinExist("ahk_id " vars.hwnd.statlas.main)) ? 1 : 0
    searchscroll := (vars.tooltip_mouse.name = "searchstring") ? 1 : 0
    snipwin := (vars.hwnd.snip.main && WinExist("ahk_id " vars.hwnd.snip.main)) ? 1 : 0
    mapkills := (settings.maptracker.kills && settings.features.maptracker) ? 1 : 0
    tabhold := (settings.hotkeys.tabblock || settings.qol.notepad || settings.qol.alarm || settings.features.actdecoder || settings.features.leveltracker || (settings.features.mapinfo && settings.mapinfo.tabtoggle) || settings.features.maptracker || settings.qol.lab) ? 1 : 0
    inv := settings.features.inventory ? 1 : 0

    If (prev.snip != snip)
    {
        prev.snip := snip
        Hotkey, If, vars.snipping_tool.GUI && WinActive("ahk_id " vars.hwnd.snipping_tool.main)
        LinuxSetHotkeys(["*SC011", "*SC01E", "*SC01F", "*SC020", "SC039", "LButton", "RButton"], snip)
    }

    If (prev.cheats != cheats)
    {
        prev.cheats := cheats
        Hotkey, If, (vars.cheatsheets.active.type = "image") && vars.hwnd.cheatsheet.main && !vars.cheatsheets.tab && WinExist("ahk_id " vars.hwnd.cheatsheet.main)
        LinuxSetHotkeys(["SC03B", "SC03C", "SC03D", "SC039", "SC002", "SC003", "SC004", "SC005", "SC006", "SC007", "SC008", "SC009", "SC00A", "SC00B"
            , "Up", "Down", "Left", "Right", "WheelUp", "WheelDown"
            , "SC01E", "SC030", "SC02E", "SC020", "SC012", "SC021", "SC022", "SC023", "SC017", "SC024", "SC025", "SC026", "SC032"
            , "SC031", "SC018", "SC019", "SC010", "SC013", "SC01F", "SC014", "SC016", "SC02F", "SC011", "SC02D", "SC02C", "SC015"
            , Hotkeys_Convert(settings.hotkeys.tab)], cheats)

        Hotkey, If, vars.cheatsheets.tab && vars.hwnd.cheatsheet.main && WinExist("ahk_id " vars.hwnd.cheatsheet.main)
        LinuxSetHotkeys(["SC039"], cheats)

        Hotkey, If, vars.general.wMouse && vars.hwnd.cheatsheet.main && (vars.general.wMouse = vars.hwnd.cheatsheet.main) && (vars.cheatsheets.active.type = "advanced")
        LinuxSetHotkeys(["*SC002", "*SC003", "*SC004", "*SC005", "SC039"], cheats)
    }

    If (prev.level != level)
    {
        prev.level := level
        Hotkey, If, vars.hwnd.leveltracker_skilltree.main && Blank(vars.leveltracker.skilltree.active1) && WinExist("ahk_id " vars.hwnd.leveltracker_skilltree.main)
        LinuxSetHotkeys(["WheelUp", "WheelDown"], level)

        Hotkey, If, vars.hwnd.leveltracker_gemcutting.main && WinExist("ahk_id " vars.hwnd.leveltracker_gemcutting.main)
        LinuxSetHotkeys(["~SC038"], level)

        Hotkey, If, vars.hwnd.leveltracker_editor.main && (vars.general.wMouse = vars.hwnd.leveltracker_editor.main)
        LinuxSetHotkeys(["WheelUp", "WheelDown"], level)

        Hotkey, If, !vars.general.drag && vars.hwnd.leveltracker_gemlinks.main && WinExist("ahk_id " vars.hwnd.leveltracker_gemlinks.main)
        LinuxSetHotkeys(["WheelUp", "WheelDown"], level)

        Hotkey, If, vars.leveltracker.skilltree_schematics.GUI && WinExist("ahk_id " vars.hwnd.skilltree_schematics.main) && !(vars.general.cMouse && InStr(vars.hwnd.skilltree_schematics.color_1bar "`," vars.hwnd.skilltree_schematics.color_2bar`, vars.general.cMouse)) && !(settings.general.dev && WinActive("ahk_exe Code.exe"))
        LinuxSetHotkeys(["RButton", "SC002", "SC003", "SC004", "SC005", "SC010", "SC012", "SC011", "~SC038", "MButton"], level)

        Hotkey, If, (vars.system.timeout = 0) && (vars.general.wMouse = vars.hwnd.leveltracker.controls) && !Blank(LLK_HasVal(vars.hwnd.leveltracker`, vars.general.cMouse))
        LinuxSetHotkeys(["*LButton", "*RButton"], level)

        Hotkey, If, settings.leveltracker.pobmanual && settings.leveltracker.pob && WinActive("ahk_exe Path of Building.exe") && !WinExist("ahk_id " vars.hwnd.leveltracker_screencap.main)
        LinuxSetHotkeys(["MButton"], level)
    }

    If (prev.actdec != actdec)
    {
        prev.actdec := actdec
        Hotkey, If, vars.actdecoder.tab && WinActive("ahk_group poe_ahk_window") && GetKeyState(settings.actdecoder.hotkey ? settings.actdecoder.hotkey : vars.hotkeys.tab`, "P")
        LinuxSetHotkeys(["*SC002", "*SC003", "*SC004", "*SC005", "*SC006", "*SC007", "*SC010"], actdec)

        Hotkey, If, (vars.system.timeout = 0) && vars.actdecoder.tab && vars.general.cMouse && !Blank(LLK_HasVal(vars.hwnd.actdecoder`, vars.general.cMouse))
        LinuxSetHotkeys(["*LButton", "*RButton"], actdec)

        Hotkey, If, vars.actdecoder.tab && !(vars.general.wMouse && !Blank(LLK_HasVal(vars.hwnd.notepad_widgets`, vars.general.wMouse)))
        LinuxSetHotkeys(["SC038", "MButton", "WheelUp", "WheelDown"], actdec)

        Hotkey, If, !vars.actdecoder.tab && vars.hwnd.actdecoder.main && WinExist("ahk_id " vars.hwnd.actdecoder.main)
        LinuxSetHotkeys(["~SC038"], actdec)
    }

    If (prev.betrayal != betrayal)
    {
        prev.betrayal := betrayal
        Hotkey, If, vars.hwnd.betrayal_prioview.main && WinExist("ahk_id " vars.hwnd.betrayal_prioview.main) || vars.betrayal.rbutton
        LinuxSetHotkeys(["RButton", "RButton UP"], betrayal)

        Hotkey, If, vars.general.wMouse && vars.hwnd.betrayal_info.main && (vars.general.wMouse = vars.hwnd.betrayal_info.main)
        LinuxSetHotkeys(["SC002", "SC003", "SC004", "SC039"], betrayal)
    }

    If (prev.sanctum != sanctum)
    {
        prev.sanctum := sanctum
        Hotkey, If, settings.features.sanctum && vars.sanctum.active && WinExist("ahk_id " vars.hwnd.sanctum.second) && !vars.sanctum.lock
        LinuxSetHotkeys(["*SC039"], sanctum)

        Hotkey, If, settings.features.sanctum && vars.sanctum.active && WinExist("ahk_id " vars.hwnd.sanctum.second)
        LinuxSetHotkeys(["*~SC038"], sanctum)

        Hotkey, If, settings.features.sanctum && vars.sanctum.active && WinExist("ahk_id " vars.hwnd.sanctum.main) && (vars.general.wMouse = vars.hwnd.sanctum.main) && vars.general.cMouse && (check := LLK_HasVal(vars.hwnd.sanctum`, vars.general.cMouse))
        LinuxSetHotkeys(["*LButton", "*RButton", "*MButton"], sanctum)

        Hotkey, If, vars.hwnd.sanctum_relics.main && LLK_IsBetween(vars.general.xMouse`, vars.sanctum.relics.coords.mouse3.x.1`, vars.sanctum.relics.coords.mouse3.x.2) && LLK_IsBetween(vars.general.yMouse`, vars.sanctum.relics.coords.mouse3.y.1`, vars.sanctum.relics.coords.mouse3.y.2)
        LinuxSetHotkeys(["~LButton"], sanctum)

        Hotkey, If, vars.hwnd.sanctum_relics.main && LLK_IsBetween(vars.general.xMouse`, vars.sanctum.relics.coords.mouse.x.1`, vars.sanctum.relics.coords.mouse.x.2) && LLK_IsBetween(vars.general.yMouse`, vars.sanctum.relics.coords.mouse.y.1`, vars.sanctum.relics.coords.mouse.y.2)
        LinuxSetHotkeys(["RButton"], sanctum)

        Hotkey, If, vars.hwnd.sanctum_relics.main && vars.general.cMouse && (vars.general.wMouse = vars.hwnd.sanctum_relics.main)
        LinuxSetHotkeys(["LButton", "RButton"], sanctum)

        Hotkey, If, vars.hwnd.sanctum_relics.main
        LinuxSetHotkeys(["*~SC038"], sanctum)
    }

    If (prev.tldr != tldr)
    {
        prev.tldr := tldr
        Hotkey, If, vars.TLDR.GUI
        LinuxSetHotkeys(["*WheelUp", "*WheelDown"], tldr)

        Hotkey, If, vars.hwnd.TLDR.main && vars.general.wMouse && (vars.general.wMouse = vars.hwnd.TLDR.main)
        LinuxSetHotkeys(["*LButton", "*SC039", "*SC002", "*SC003", "*SC004", "*SC005", "*SC006"], tldr)

        Hotkey, If, vars.hwnd.TLDR.main && WinExist("ahk_id " vars.hwnd.TLDR.main)
        LinuxSetHotkeys(["~SC02A", "~SC02A UP"], tldr)
    }

    If (prev.trigger != trigger)
    {
        prev.trigger := trigger
        Hotkey, If, (settings.features.iteminfo && settings.iteminfo.trigger || settings.features.mapinfo && settings.mapinfo.trigger) && vars.general.shift_trigger && (vars.general.wMouse = vars.hwnd.poe_client)
        LinuxSetHotkeys(["~+LButton UP", "+RButton"], trigger)

        Hotkey, If, (settings.features.iteminfo && settings.iteminfo.trigger || settings.features.mapinfo && settings.mapinfo.trigger) && !vars.general.shift_trigger && (vars.general.wMouse = vars.hwnd.poe_client) && Screenchecks_PixelSearch("inventory")
        LinuxSetHotkeys(["~+RButton UP"], trigger)
    }

    If (prev.exchange != exchange)
    {
        prev.exchange := exchange
        Hotkey, If, vars.hwnd.exchange.main && WinExist("ahk_id " vars.hwnd.exchange.main)
        LinuxSetHotkeys(["~SC038"], exchange)

        Hotkey, If, vars.hwnd.exchange.main && (vars.general.wMouse = vars.hwnd.exchange.main)
        LinuxSetHotkeys(["*WheelUp", "*WheelDown"], exchange)

        Hotkey, If, vars.hwnd.exchange.main && Exchange_coords() && WinExist("ahk_id " vars.hwnd.exchange.main) && (WinActive("ahk_id " vars.hwnd.exchange.main) || WinActive("ahk_id " vars.hwnd.poe_client))
        LinuxSetHotkeys(["~LButton", "~RButton", "SC039"], exchange)
    }

    If (prev.lab != lab)
    {
        prev.lab := lab
        Hotkey, If, (vars.system.timeout = 0) && vars.general.wMouse && !Blank(LLK_HasVal(vars.hwnd.lab`, vars.general.wMouse)) && vars.general.cMouse && !Blank(LLK_HasVal(vars.hwnd.lab`, vars.general.cMouse))
        LinuxSetHotkeys(["*LButton", "*RButton"], lab)

        Hotkey, If, (vars.system.timeout = 0) && vars.general.wMouse && (LLK_HasVal(vars.hwnd.lab`, vars.general.wMouse) = "button")
        LinuxSetHotkeys(["*LButton", "*RButton"], lab)

        Hotkey, If, (vars.system.timeout = 0) && vars.general.wMouse && !Blank(LLK_HasVal(vars.hwnd.lab`, vars.general.wMouse)) && vars.general.cMouse && Blank(LLK_HasVal(vars.hwnd.lab`, vars.general.cMouse))
        LinuxSetHotkeys(["*LButton", "*RButton"], lab)
    }

    If (prev.filler != filler)
    {
        prev.filler := filler
        Hotkey, If, vars.general.wMouse && (vars.general.wMouse = vars.hwnd.ClientFiller)
        LinuxSetHotkeys(["*MButton", "*LButton", "*RButton"], filler)
    }

    If (prev.maploot != maploot)
    {
        prev.maploot := maploot
        Hotkey, If, (vars.system.timeout = 0) && settings.maptracker.loot && (vars.general.xMouse > vars.monitor.x + vars.monitor.w/2)
        LinuxSetHotkeys(["~*^LButton", "^RButton"], maploot)
    }

    If (prev.cfedit != cfedit)
    {
        prev.cfedit := cfedit
        Hotkey, If, vars.cloneframes.editing && vars.general.cMouse && !Blank(LLK_HasVal(vars.cloneframes.scroll`, vars.general.cMouse))
        LinuxSetHotkeys(["*WheelUp", "*WheelDown"], cfedit)

        Hotkey, If, (vars.general.wMouse != vars.hwnd.settings.main) && WinExist("LLK-UI: Clone-Frames Borders")
        LinuxSetHotkeys(["*LButton", "*RButton", "*MButton"], cfedit)
    }

    If (prev.alarm != alarm)
    {
        prev.alarm := alarm
        Hotkey, If, (vars.system.timeout = 0) && (vars.general.wMouse = vars.hwnd.alarm.main) && !Blank(LLK_HasVal(vars.hwnd.alarm`, vars.general.cMouse))
        LinuxSetHotkeys(["*LButton", "*RButton"], alarm)

        Hotkey, If, (vars.system.timeout = 0) && (vars.general.wMouse = vars.hwnd.alarm.alarm_set.main) && vars.general.cMouse && InStr(vars.hwnd.alarm.alarm_set.start "`," vars.hwnd.alarm.alarm_set.cancel`, vars.general.cMouse)
        LinuxSetHotkeys(["*LButton"], alarm)
    }

    If (prev.lootfilter != lootfilter)
    {
        prev.lootfilter := lootfilter
        Hotkey, If, vars.lootfilter.update_pending.1 && (vars.general.wMouse = vars.hwnd.lootfilter.main)
        LinuxSetHotkeys(["LButton", "RButton"], lootfilter)

        Hotkey, If, vars.lootfilter.update_applied && (vars.general.wMouse && vars.general.wMouse = vars.hwnd.lootfilter.main) && vars.general.cMouse && !InStr(vars.hwnd.lootfilter.update_check "`," vars.hwnd.lootfilter.filter_apply "`," vars.hwnd.lootfilter.filter_apply_bar`, vars.general.cMouse)
        LinuxSetHotkeys(["LButton", "RButton"], lootfilter)

        Hotkey, If, vars.hwnd.lootfilter.main && (vars.general.wMouse && vars.general.wMouse = vars.hwnd.lootfilter.main)
        LinuxSetHotkeys(["WheelUp", "WheelDown", "MButton"], lootfilter)
    }

    If (prev.radial != radial)
    {
        prev.radial := radial
        Hotkey, If, vars.hwnd.radial.main && vars.general.cMouse && LLK_HasVal(vars.hwnd.radial`, vars.general.cMouse)
        LinuxSetHotkeys(["LButton", "RButton"], radial)
    }

    If (prev.stash != stash)
    {
        prev.stash := stash
        Hotkey, If, LinuxStashHeader()
        LinuxSetHotkeys(["~WheelUp", "~WheelDown"], stash)

        Hotkey, If, vars.hwnd.stash.main && WinExist("ahk_id " vars.hwnd.stash.main) && InStr(vars.stash.hover`, "tab_")
        LinuxSetHotkeys(["*~LButton"], stash)

        Hotkey, If, vars.hwnd.stash.main && WinExist("ahk_id " vars.hwnd.stash.main) && IsObject(vars.stash.regex) && LLK_IsBetween(vars.general.xMouse`, vars.client.x + vars.stash.regex.x`, vars.client.x + vars.stash.regex.x + vars.stash.regex.w) && LLK_IsBetween(vars.general.yMouse`, vars.client.y + vars.stash.regex.y`, vars.client.y + vars.stash.regex.y + vars.stash.regex.h)
        LinuxSetHotkeys(["LButton"], stash)

        Hotkey, If, vars.hwnd.stash.main && WinActive("ahk_id " vars.hwnd.poe_client) && WinExist("ahk_id " vars.hwnd.stash.main)
        LinuxSetHotkeys(["*SC002", "*SC003", "*SC004", "*SC005", "*SC006"], stash)

        Hotkey, If, vars.hwnd.stash.main && vars.stash.hover && !InStr(vars.stash.hover`, "tab_") && WinActive("ahk_id " vars.hwnd.poe_client) && WinExist("ahk_id " vars.hwnd.stash.main)
        LinuxSetHotkeys(["SC039", "SC038"], stash)
    }

    If (prev.stash_picker != stash_picker)
    {
        prev.stash_picker := stash_picker
        Hotkey, If, vars.hwnd.stash_picker.main && vars.general.cMouse && WinExist("ahk_id " vars.hwnd.stash_picker.main) && LLK_PatternMatch(LLK_HasVal(vars.hwnd.stash_picker`, vars.general.cMouse)`, ""`, ["confirm_"`, "bulk"])
        LinuxSetHotkeys(["WheelUp", "WheelDown", "MButton"], stash_picker)
    }

    If (prev.mapinfo != mapinfo)
    {
        prev.mapinfo := mapinfo
        Hotkey, If, !vars.mapinfo.toggle && (vars.system.timeout = 0) && (vars.general.wMouse = vars.hwnd.poe_client) && WinExist("ahk_id "vars.hwnd.mapinfo.main)
        LinuxSetHotkeys(["LButton"], mapinfo)
    }

    If (prev.mapmods != mapmods)
    {
        prev.mapmods := mapmods
        Hotkey, If, (vars.system.timeout = 0) && ((vars.general.wMouse = vars.hwnd.mapinfo.main) && !Blank(LLK_HasVal(vars.hwnd.mapinfo`, vars.general.cMouse)) || (vars.general.wMouse = vars.hwnd.settings.main) && InStr(LLK_HasVal(vars.hwnd.settings`, vars.general.cMouse)`, "mapmod_"))
        LinuxSetHotkeys(["*SC002", "*SC003", "*SC004", "*SC005", "*SC039", "*RButton"], mapmods)
    }

    If (prev.iteminfo != iteminfo)
    {
        prev.iteminfo := iteminfo
        Hotkey, If, (vars.system.timeout = 0) && settings.features.iteminfo && vars.general.wMouse && (vars.general.wMouse = vars.hwnd.iteminfo.main) && WinActive("ahk_group poe_ahk_window")
        LinuxSetHotkeys(["*LButton", "*RButton"], iteminfo)

        Hotkey, If, (vars.hwnd.iteminfo.main && WinExist("ahk_id " vars.hwnd.iteminfo.main) || vars.hwnd.iteminfo_markers.1 && WinExist("ahk_id " vars.hwnd.iteminfo_markers.1)) && (vars.general.wMouse = vars.hwnd.poe_client)
        LinuxSetHotkeys(["~LButton"], iteminfo)
    }

    If (prev.itemcmp != itemcmp)
    {
        prev.itemcmp := itemcmp
        Hotkey, If, (vars.system.timeout = 0) && settings.features.iteminfo && vars.general.wMouse && !Blank(LLK_HasVal(vars.hwnd.iteminfo_comparison`, vars.general.wMouse))
        LinuxSetHotkeys(["LButton", "RButton"], itemcmp)
    }

    If (prev.maptracker != maptracker)
    {
        prev.maptracker := maptracker
        Hotkey, If, (vars.system.timeout = 0) && (vars.general.wMouse = vars.hwnd.maptracker.main) && !Blank(LLK_HasVal(vars.hwnd.maptracker`, vars.general.cMouse))
        LinuxSetHotkeys(["*LButton", "*RButton"], maptracker)

        Hotkey, If, (vars.system.timeout = 0) && (vars.general.wMouse = vars.hwnd.maptracker.main)
        LinuxSetHotkeys(["*LButton", "*RButton"], maptracker)
    }

    If (prev.notepad != notepad)
    {
        prev.notepad := notepad
        Hotkey, If, vars.hwnd.notepad.main && (vars.general.cMouse = vars.hwnd.notepad.note) && WinActive("ahk_id " vars.hwnd.notepad.main)
        LinuxSetHotkeys(["*RButton"], notepad)

        Hotkey, If, (vars.system.timeout = 0) && vars.general.wMouse && !Blank(LLK_HasVal(vars.hwnd.notepad_widgets`, vars.general.wMouse))
        LinuxSetHotkeys(["*LButton", "*RButton", "*WheelUp", "*WheelDown"], notepad)
    }

    If (prev.searchctx != searchctx)
    {
        prev.searchctx := searchctx
        Hotkey, If, vars.hwnd.searchstrings_context && WinExist("ahk_id " vars.hwnd.searchstrings_context) && (vars.general.wMouse = vars.hwnd.poe_client)
        LinuxSetHotkeys(["~LButton"], searchctx)
    }

    If (prev.omnictx != omnictx)
    {
        prev.omnictx := omnictx
        Hotkey, If, vars.hwnd.omni_context.main && WinExist("ahk_id " vars.hwnd.omni_context.main) && (vars.general.wMouse = vars.hwnd.poe_client)
        LinuxSetHotkeys(["~LButton"], omnictx)
    }

    If (prev.async != async)
    {
        prev.async := async
        Hotkey, If, vars.hwnd.async.main && WinExist("ahk_id " vars.hwnd.async.main)
        LinuxSetHotkeys(["~SC038"], async)
    }

    If (prev.anoints != anoints)
    {
        prev.anoints := anoints
        Hotkey, If, vars.hwnd.anoints.main && (vars.general.wMouse = vars.hwnd.anoints.main) && IsNumber(SubStr(LLK_HasVal(vars.hwnd.anoints`, vars.general.cMouse)`, 1`, 1))
        LinuxSetHotkeys(["WheelUp", "WheelDown"], anoints)
    }

    If (prev.statlas != statlas)
    {
        prev.statlas := statlas
        Hotkey, If, vars.hwnd.statlas.main && (vars.general.cMouse = vars.hwnd.statlas.tier)
        LinuxSetHotkeys(["WheelUp", "WheelDown"], statlas)

        Hotkey, If, vars.hwnd.statlas.main
        LinuxSetHotkeys(["WheelUp", "WheelDown"], statlas)
    }

    If (prev.searchscroll != searchscroll)
    {
        prev.searchscroll := searchscroll
        Hotkey, If, (vars.tooltip_mouse.name = "searchstring")
        LinuxSetHotkeys(["SC001", "WheelUp", "WheelDown"], searchscroll)
    }

    If (prev.snipwin != snipwin)
    {
        prev.snipwin := snipwin
        Hotkey, If, WinActive("ahk_id "vars.hwnd.snip.main)
        LinuxSetHotkeys(["SC001", "*Up", "*Down", "*Left", "*Right"], snipwin)
    }

    If (prev.mapkills != mapkills)
    {
        prev.mapkills := mapkills
        Hotkey, If, settings.maptracker.kills && settings.features.maptracker && (vars.maptracker.refresh_kills = 1)
        LinuxSetHotkeys([Hotkeys_Convert(settings.hotkeys.omnikey)], mapkills)
    }

    If (prev.tabhold != tabhold)
    {
        prev.tabhold := tabhold
        Hotkey, IfWinActive, ahk_group poe_ahk_window
        LinuxSetHotkeys([Hotkeys_Convert(settings.hotkeys.tab)], tabhold)
    }

    If (prev.inv != inv)
    {
        prev.inv := inv
        Hotkey, IfWinActive, ahk_group poe_window
        LinuxSetHotkeys(["~SC017", "F6"], inv)
    }

    Hotkey, If
}

LinuxSetHotkeys(keys, on)
{
    local
    mode := on ? "On" : "Off"
    For _, key in keys
        If (key != "")
            Hotkey, %key%, %mode%, UseErrorLevel
}
