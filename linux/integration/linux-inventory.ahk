#NoEnv
#NoTrayIcon
#SingleInstance Force
#Requires AutoHotkey >=1.1.36 <2 64-bit
#IfTimeout 100
#Include %A_ScriptDir%\linux-capture.ahk
#Include %A_ScriptDir%\linux-observe.ahk
#Include %A_ScriptDir%\linux-input.ahk
#Include %A_ScriptDir%\..\app\data\External Functions.ahk
#Include %A_ScriptDir%\..\app\modules\profile-path.ahk
SetBatchLines, -1
CoordMode, Mouse, Screen
CoordMode, ToolTip, Screen
EnvGet, spool, EXILE_UI_OCR
EnvGet, managed, EXILE_UI_MANAGED
EnvGet, inputSession, EXILE_UI_SESSION
EnvGet, inputActions, EXILE_UI_ACTIONS
inputActions := "," inputActions ",", control := spool "\control"
dir := spool "\inventory\"
game := WinExist("ahk_class POEWindowClass")
If !game || !spool || !FileExist(spool)
    ExitApp
token := Gdip_Startup()
If !token
    ExitApp
armed := 0, session := "", serial := 0, grids := {}, sending := 0, invEnabled := 1
focusGeneration := 0
OnExit("InventoryReleaseCopy")
pendingOpen := "", pendingOx := 0, pendingOy := 0, pendingTries := 0
SetKeyDelay, 12, 45
hideoutUntil := 0
OnMessage(0x8002, "InventoryTrigger")
OnMessage(0x8003, "InventoryArea")
InventoryHotkeys(0, 0, 0)
InventoryProfile()
SetTimer, InventoryProfile, 1000
SetTimer, InventoryWatch, 150
If (managed && inputSession)
{
    SetTimer, InputState, 50
    SetTimer, InputPoll, 10
}
If LinuxObserveInit("wine")
    SetTimer, InventoryObserve, 40
Return

InventoryObserve:
    LinuxObserve(1)
Return

#IfWinActive ahk_class POEWindowClass
~SC017::
F6::
    LinuxObserve(A_ThisHotkey = "F6" ? 26 : 28)
    InventoryOpen(A_ThisHotkey = "F6")
Return
#IfWinActive

InventoryTrigger(wParam)
{
    InventoryOpen(wParam ? 1 : 0)
    Return 0
}

InventoryArea(inHideout)
{
    global hideoutUntil
    ; Stop probing if the main process or its log reader goes away.
    hideoutUntil := inHideout ? A_TickCount + 2500 : 0
    Return 0
}

InventoryOpen(isF6)
{
    global game, dir, session, invEnabled, hideoutUntil
    If !invEnabled || !WinActive("ahk_id " game)
        Return
    ; In hideouts I can also close the bag. Let the panel watcher handle both directions.
    If (!isF6 && A_TickCount < hideoutUntil)
        Return
    InventoryClear()
    session := dir DllCall("GetCurrentProcessId") "-" A_TickCount
    SetTimer, InventoryCapture, % (isF6 ? -30 : -280)
}

#If InventoryInside()
*XButton1::
*XButton2::
    button := SubStr(A_ThisHotkey, 2)
    LinuxObserve(button = "XButton1" ? 8 : 9)
    InventoryTrace(button)
    InventoryCopy(InventoryRequest(session, button = "XButton1" ? 8 : 9))
    KeyWait, %button%, T2
Return

#If !sending && InventoryInside()
~$LAlt::
~$RAlt::
    InventoryAlt(session, SubStr(A_ThisHotkey, 3))
Return

~$^SC02E::
    LinuxObserve(10)
    InventoryTrace("manual copy")
    InventoryCopy(InventoryRequest(session, 10))
    KeyWait, SC02E, T2
Return
#If

; Even an inactive #If mouse binding sends every motion through Wine's hook.
; Keep keyboard shortcuts armed, but unregister all mouse buttons over the Atlas.
InventoryWatchMouse()
{
    global armed, game, grids, managed
    If !armed
        Return
    focused := InventoryFocused()
    key := focused ? InventoryInside() : ""
    g := grids.inventory
    native := managed || (g.buttons && FileExist(g.buttons))
    ; A drag can start outside the bag. Only clear a frame on release if
    ; the press itself was inside, even when the pointer has since left.
    held := InventoryLeftHeld()
    If (native && focused && held && !g.held && key = "inventory")
        InventoryLeftDown()
    If (g.held && !held && IsObject(g.click) && native)
        InventoryLeftClick()
    If IsObject(g)
        g.held := !!held
    over := focused && ((key && !(native && key = "inventory")) || InventoryTabHit())
    ; Never arm halfway through a drag. A click that began on an item must
    ; still deliver its release if the cursor moves out of the grid.
    If (focused && (over || IsObject(g.click)) && held)
        Return
    InventoryHotkeys(over, 1, grids.HasKey("shop"))
    If (!managed && native && FileExist(g.buttons ".press"))
        InventorySidePress(g)
}

InventorySidePress(g)
{
    global session, sending, grids
    path := g.buttons ".press"
    FileRead, data, %path%
    FileDelete, %path%
    If (sending || !RegExMatch(data, "^(8|9) (\d+) (\d+)$", hit))
        Return
    ; Never copy a different item if the pointer moved during delivery.
    target := InventoryRequest(session, hit1)
    If (grids.inventory != g || target.key != "inventory")
        Return
    If (target.col != Floor((hit2 - g.x) * g.cols / g.w) || target.row != Floor((hit3 - g.y) * g.rows / g.h))
        Return
    LinuxObserve(hit1)
    InventoryTrace(hit1 = 8 ? "XButton1" : "XButton2")
    InventoryCopy(target)
}

InventoryLeftHeld()
{
    Return DllCall("GetAsyncKeyState", "Int", 0x01, "Short") & 0x8000
}

InventoryHotkeys(mouseOn, armedOn, shopOn)
{
    local
    global managed
    static mouse := -1, wheel := -1, aState := -1, tState := -1
    If (mouseOn != mouse)
    {
        mouse := mouseOn
        mode := mouseOn ? "On" : "Off"
        Hotkey, IfWinActive, ahk_class POEWindowClass
        Hotkey, ~*LButton, InventoryLeftDown, %mode%
        Hotkey, ~*LButton Up, InventoryLeftClick, %mode%
        Hotkey, If, InventoryInside()
        If managed
            mode := "Off"
        Hotkey, *XButton1, %mode%
        Hotkey, *XButton2, %mode%
        Hotkey, If
    }
    If (wheel != (mouseOn && shopOn))
    {
        wheel := mouseOn && shopOn
        mode := wheel ? "On" : "Off"
        Hotkey, IfWinActive, ahk_class POEWindowClass
        Hotkey, ~*WheelUp, InventoryShopWheel, %mode%
        Hotkey, ~*WheelDown, InventoryShopWheel, %mode%
        Hotkey, IfWinActive
    }
    If (armedOn != aState)
    {
        aState := armedOn
        mode := armedOn ? "On" : "Off"
        SetTimer, InventoryWatchMouse, % armedOn ? 15 : "Off"
        Hotkey, If, !sending && InventoryInside()
        Hotkey, ~$LAlt, % managed ? "Off" : mode
        Hotkey, ~$RAlt, % managed ? "Off" : mode
        Hotkey, ~$^SC02E, %mode%
        Hotkey, If
    }
    If (shopOn != tState)
    {
        tState := shopOn
        mode := shopOn ? "On" : "Off"
        Hotkey, IfWinActive, ahk_class POEWindowClass
        Hotkey, ~*Left, InventoryTab, %mode%
        Hotkey, ~*Right, InventoryTab, %mode%
        Hotkey, IfWinActive
    }
}

InventoryProfile()
{
    local
    global invEnabled, managed
    static lastConfig, lastEnabled, lastLocalHook := -1
    config := Profiles_ActiveDir(A_ScriptDir "\..\app\ini 2") "\config.ini"
    IniRead, enabled, %config%, features, enable inventory, 1
    invEnabled := enabled != "0" ? 1 : 0
    ; When Exile UI.ahk is running, it forwards I/F6 via WM_APP+2 so this process
    ; keeps 0 WH_KEYBOARD_LL / WH_MOUSE_LL hooks installed during combat.
    prevHidden := A_DetectHiddenWindows, prevMode := A_TitleMatchMode
    DetectHiddenWindows, On
    SetTitleMatchMode, 2
    delegated := WinExist("Exile UI.ahk - AutoHotkey ahk_class AutoHotkey") ? 1 : 0
    SetTitleMatchMode, %prevMode%
    DetectHiddenWindows, %prevHidden%
    localHook := (invEnabled && !managed && !delegated) ? 1 : 0
    If (config != lastConfig || invEnabled != lastEnabled)
    {
        InventoryClear()
        lastConfig := config, lastEnabled := invEnabled
    }
    If (localHook != lastLocalHook)
    {
        lastLocalHook := localHook
        mode := localHook ? "On" : "Off"
        Hotkey, IfWinActive, ahk_class POEWindowClass
        Hotkey, F6, %mode%
        Hotkey, ~SC017, %mode%
        Hotkey, IfWinActive
    }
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
    If (armed && !InventoryServiceReady())
    {
        InventoryClear("overlay unavailable")
        Return
    }
    ; Stale Shift turns clicks into attacks. Stale Alt turns Ctrl+click into a chat link.
    If !managed
        InventoryCheckModifiers()
    If armed
        InventoryTouchPanels(grids)
    ; Defer automatic panel captures until the drag ends.
    If InventoryLeftHeld() && WinActive("ahk_id " game)
        Return
    If armed
        InventoryCheckPanels()
    Else If (session && !WinActive("ahk_id " game))
        InventoryClear()
    If (invEnabled && A_TickCount < hideoutUntil && !pendingOpen && (!session || (armed && !grids.HasKey("inventory"))))
        InventoryDetectBag()
Return

InventoryServiceReady()
{
    folder := LinuxCaptureFolder()
    Return !FileExist(folder) || FileExist(folder "\overlay")
}

; Expire the native layers and side buttons if this process stops.
InventoryTouchPanels(grids)
{
    static last := 0
    If (A_TickCount - last < 500 && A_TickCount >= last)
        Return
    last := A_TickCount
    For _, panel in grids
        If panel.view
            FileSetTime,, % panel.view
}

InventoryModifierKeys()
{
    local
    static keys := {160: "LShift", 161: "RShift", 162: "LControl", 163: "RControl"
        , 164: "LAlt", 165: "RAlt"}
    release := ""
    For vk, name in keys
        If (DllCall("GetAsyncKeyState", "Int", vk, "Short") & 0x8000)
            release .= "{" name " up}"
    Return release
}

InventoryModifiersIdle(folder)
{
    local
    start := A_TickCount
    path := folder "\" DllCall("GetCurrentProcessId") "-" start "-modifiers"
    FileAppend,, % path ".grab"
    If ErrorLevel
        Return 0
    While (FileExist(path ".grab") && A_TickCount - start < 120)
        Sleep, 10
    Try FileDelete, % path ".grab"
    idle := FileExist(path ".idle") && A_TickCount - start < 120
    Try FileDelete, % path ".idle"
    LinuxObserve(idle ? 15 : FileExist(path ".busy") ? 16 : 17)
    Try FileDelete, % path ".busy"
    Return idle
}

; Only release the same stale keys after two independent Gamescope replies.
; The cursor can leave the bag before the physical key comes up.
InventoryCheckModifiers()
{
    local
    global game, invEnabled, sending
    static previous := "", checked := 0
    last := previous, previous := ""
    If (!invEnabled || sending || !WinActive("ahk_id " game) || InventoryLeftHeld()
        || !(release := InventoryModifierKeys()))
        Return
    folder := LinuxCaptureFolder()
    If !FileExist(folder "\overlay")
        Return
    If (!InventoryModifiersIdle(folder) || !invEnabled || sending || !WinActive("ahk_id " game)
        || InventoryLeftHeld() || InventoryModifierKeys() != release)
        Return
    If (last = release && A_TickCount - checked >= 75 && A_TickCount - checked < 500)
    {
        SendEvent, % "{Blind}" release
        LinuxObserve(14)
        InventoryTrace("released stale modifiers " release)
        Return
    }
    previous := release, checked := A_TickCount
}

InventoryDetectBag()
{
    local
    global game, session, invEnabled, hideoutUntil
    If !WinActive("ahk_id " game)
        Return
    id := session
    WinGetPos, ox, oy, width, height, ahk_id %game%
    If (width != 3440 || height != 1440 || InventoryPanelVisible("inventory", {corner: ""}, ox, oy) != 1)
        Return
    If (id != session || !invEnabled || A_TickCount >= hideoutUntil)
        Return
    InventoryTrace("hideout inventory detected")
    ; Keep an open shop and its tab in the same session when the bag appears later.
    If id
        InventoryCapture()
    Else
        InventoryOpen(1)
}

; Tooltips can cover the title. Use the same corner as Exile UI screen checks,
; ignoring flat backgrounds that would also match a closed panel.
InventoryCorner(ox, oy)
{
    bmp := LinuxGameBitmap(ox + 3424, oy, 16, 16)
    If (bmp <= 0)
        Return ""
    a := Gdip_GetPixel(bmp, 15, 0), b := Gdip_GetPixel(bmp, 15, 6)
    c := Gdip_GetPixel(bmp, 9, 0), d := Gdip_GetPixel(bmp, 3, 12)
    Gdip_DisposeImage(bmp)
    If (a = b && b = c && c = d)
        Return ""
    Return a "/" b "/" c "/" d
}

; The title and tab samples match inventory_visible and shop_visible.
InventoryPanelVisible(key, g, ox, oy)
{
    static bagGold := [[355,88],[438,96],[462,96],[471,95],[522,90],[377,98],[394,101],[520,95]]
    static bagInk := [[363,92],[415,102],[489,96]]
    static shopGold := [[333,91],[356,96],[408,91],[438,89],[457,96],[492,96],[534,94],[553,94]]
    static shopInk := [[366,96],[385,99],[397,95],[450,95],[499,96],[505,97]]
    static shopTab := [[257,139],[265,157],[324,139],[330,153]]
    static earnings := [[360,133],[385,158],[415,135],[511,136]]
    bag := key = "inventory"
    left := bag ? 320 : 250
    x := ox + (bag ? 2555 : 0) + left
    bmp := LinuxGameBitmap(x, oy + 80, bag ? 240 : 310, bag ? 28 : 84)
    If (bmp <= 0)
        Return -1
    gold := 0, ink := 0
    For _, p in (bag ? bagGold : shopGold)
    {
        c := Gdip_GetPixel(bmp, p.1 - left, p.2 - 80)
        gold += (((c >> 16) & 255) >= 190 && ((c >> 8) & 255) >= 190)
    }
    For _, p in (bag ? bagInk : shopInk)
    {
        c := Gdip_GetPixel(bmp, p.1 - left, p.2 - 80)
        ink += (((c >> 16) & 255) < 65 && ((c >> 8) & 255) < 65 && (c & 255) < 65)
    }
    If !bag
    {
        selected := 0, inactive := 0
        For _, p in shopTab
        {
            red := (Gdip_GetPixel(bmp, p.1 - left, p.2 - 80) >> 16) & 255
            selected += (red > 55 && red < 145)
        }
        For _, p in earnings
            inactive += (((Gdip_GetPixel(bmp, p.1 - left, p.2 - 80) >> 16) & 255) > 155)
    }
    Gdip_DisposeImage(bmp)
    If !bag
        Return gold >= 6 && ink >= 5 && selected >= 3 && inactive >= 3
    If (gold >= 6 && ink >= 2)
    {
        If !g.HasKey("corner")
            g.corner := InventoryCorner(ox, oy)
        Return 1
    }
    Return g.corner != "" && g.corner = InventoryCorner(ox, oy)
}

InventoryCheckPanels()
{
    global game, grids, armed, session
    id := session
    active := InventoryFocused()
    If active
        WinGetPos, ox, oy, width, height, ahk_id %game%
    closed := []
    For key, g in grids
    {
        If active && (width != 3440 || height != 1440 || ox != g.ox || oy != g.oy)
            Return InventoryClear("window changed")
        ; Gamescope can keep Wine focused while another host window is active.
        ; An unavailable capture must not discard previously evaluated items.
        visible := active ? InventoryPanelVisible(key, g, ox, oy) : -1
        If (id != session)
            Return
        If (visible < 0)
        {
            If !g.paused
            {
                g.paused := 1, g.click := ""
                InventoryHidePanel(key, g, 1)
            }
            Continue
        }
        If !visible
        {
            ; Ignore brief occlusion and transition frames.
            g.misses += 1
            If (g.misses >= 3)
                closed.Push(key)
            Continue
        }
        g.misses := 0
        If g.paused
        {
            g.paused := 0
            InventoryBadge(key, g)
            If (g.bitmap && !g.view)
                InventoryShowFrame(key, g)
        }
    }
    If (!closed.Length() || id != session)
        Return
    If (closed.Length() = grids.Count())
        Return InventoryClear("panels closed")
    For _, key in closed
    {
        InventoryTrace("closed " key)
        InventoryHidePanel(key, grids.Delete(key))
    }
    armed := grids.Count()
    InventoryWatchMouse()
}

InventoryInside()
{
    global armed, game, grids
    If !armed || !WinActive("ahk_id " game)
        Return 0
    MouseGetPos, mx, my
    For key, g in grids
        If (!g.paused && !g.misses && mx >= g.x && mx < g.x + g.w && my >= g.y && my < g.y + g.h)
            Return key
    Return 0
}

InventoryLeftDown()
{
    global grids
    ; Remember the target before the cursor moves to the next item.
    If grids.HasKey("inventory")
    {
        g := grids.inventory
        g.click := ""
        If (InventoryCell(col, row) = "inventory")
            g.click := {col: col, row: row}
    }
}

InventoryLeftClick()
{
    global session, game, grids
    If !session || !WinActive("ahk_id " game)
        Return
    g := grids.inventory
    If IsObject(g.click)
    {
        cell := g.click, g.click := ""
        g.revision += 1
        InventoryQueueFrame("inventory", g, cell.col, cell.row)
    }
    Else If InventoryTabHit()
        InventoryTab()
}

InventoryTabHit()
{
    global grids, armed
    If !armed || !grids.HasKey("shop")
        Return 0
    MouseGetPos, mx, my
    g := grids.shop
    ; The coloured tabs sit between the Shop/Earnings selector and the grid.
    Return (!g.paused && !g.misses && mx >= g.x && mx < g.x + g.w && my >= g.y - 47 && my < g.y)
}

InventoryTab()
{
    global armed, grids, game
    If !armed || !grids.HasKey("shop") || !WinActive("ahk_id " game)
        Return
    g := grids.shop
    g.tab += 1
    g.pending := 1
    If g.bitmap
        FileDelete, % g.bitmap
    g.bitmap := ""
    If g.view
        InventoryPublishView(g)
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
        Return InventoryFailure("unexpected window size " width "x" height)
    file := session "_tab" g.tab
    shot := LinuxGameBitmap(ox, oy, 885, 1140)
    If (shot <= 0)
        Return InventoryFailure("screen capture failed")
    err := Gdip_SaveBitmapToFile(shot, file ".bmp")
    Gdip_DisposeImage(shot)
    If err
        Return InventoryFailure("cannot save capture " err)
    FileMove, % file ".bmp", % file ".job"
    If ErrorLevel
        Return InventoryFailure("cannot queue shop capture")
    g.pending := 0
    InventoryTrace("shop tab " g.tab)
}

InventoryFailure(reason)
{
    InventoryTrace("ERROR " reason)
    InventoryClear()
}

InventoryTrace(event)
{
    global spool
    FileAppend, % A_Now " " event Chr(10), % spool "\inventory.log"
}

InventoryClear(reason := "")
{
    global session, armed, grids, pendingOpen, pendingTries
    SetTimer, InventoryCapture, Off
    SetTimer, InventoryPollReady, Off
    SetTimer, InventoryRefreshShop, Off
    SetTimer, InventoryPollFrames, Off
    pendingOpen := "", pendingTries := 0
    InventoryHotkeys(0, 0, 0)
    If armed
        InventoryTrace("reset " (reason != "" ? reason : A_ThisHotkey))
    armed := 0
    If session
        FileAppend, % "close", % session "_close.job"
    session := ""
    For key, g in grids
        InventoryHidePanel(key, g)
    grids := {}
}

InventoryCapture()
{
    global session, game, pendingOpen, pendingOx, pendingOy, pendingTries
    id := session
    If !id
        Return
    If !WinActive("ahk_id " game)
        Return InventoryClear()
    WinGetPos, ox, oy, width, height, ahk_id %game%
    If (width != 3440 || height != 1440)
        Return InventoryFailure("unexpected window size " width "x" height)
    ; Capture only the two 885x1140 edge panels instead of the full 3440x1140 screen.
    leftShot := LinuxGameBitmap(ox, oy, 885, 1140)
    rightShot := leftShot > 0 ? LinuxGameBitmap(ox + 2555, oy, 885, 1140) : 0
    If (leftShot <= 0 || rightShot <= 0)
    {
        If (leftShot > 0)
            Gdip_DisposeImage(leftShot)
        If (rightShot > 0)
            Gdip_DisposeImage(rightShot)
        Return InventoryFailure("panel capture failed")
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
        Return InventoryFailure("panel composition failed")
    }
    file := id "_open"
    err := Gdip_SaveBitmapToFile(bmp, file ".bmp")
    Gdip_DisposeImage(bmp)
    If (id != session)
        Return
    If err
        Return InventoryFailure("cannot save capture " err)
    FileMove, % file ".bmp", % file ".job"
    If ErrorLevel
        Return InventoryFailure("cannot queue panel capture")
    pendingOpen := id, pendingOx := ox, pendingOy := oy, pendingTries := 0
    SetTimer, InventoryPollReady, 25
}

InventoryPollReady()
{
    global session, armed, game, grids, pendingOpen, pendingOx, pendingOy, pendingTries
    id := pendingOpen
    If (!id || id != session)
    {
        SetTimer, InventoryPollReady, Off
        pendingOpen := ""
        Return
    }
    If !WinActive("ahk_id " game)
        Return InventoryClear()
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
                Return InventoryFailure("invalid grid description")
            If grids.HasKey(key)
                Continue
            g := {x: pendingOx + fields[2], y: pendingOy + fields[3], w: fields[4], h: fields[5]
                , cols: fields[6], rows: fields[7], layer: 0, tab: 0, pending: 0, revision: 0, queue: []
                , ox: pendingOx, oy: pendingOy, misses: 0, paused: 0, bitmap: ""}
            grids[key] := g
            InventoryBadge(key, g)
            InventoryTrace("armed " key)
        }
        armed := grids.Count()
        InventoryHotkeys(0, 1, grids.HasKey("shop"))
        InventoryWatchMouse()
        Return
    }
    If (++pendingTries >= 36)
    {
        SetTimer, InventoryPollReady, Off
        pendingOpen := ""
        If (id = session)
            InventoryFailure("no grid response")
    }
}

InventoryCell(ByRef col, ByRef row)
{
    global grids
    If !(key := InventoryInside())
        Return 0
    MouseGetPos, mx, my
    g := grids[key]
    col := Floor((mx - g.x) * g.cols / g.w)
    row := Floor((my - g.y) * g.rows / g.h)
    Return (col >= 0 && col < g.cols && row >= 0 && row < g.rows) ? key : 0
}

InventoryFocused()
{
    global game, focusGeneration
    static active := 0
    current := WinActive("ahk_id " game)
    If (active && !current)
        focusGeneration += 1
    active := current
    Return active
}

InventoryRequest(id, source)
{
    global session, game, grids, focusGeneration
    ; The source is one of the four fixed inventory actions in linux-observe.
    If (source != 4 && source != 8 && source != 9 && source != 10)
        Return
    If (!id || id != session || !InventoryFocused() || !(key := InventoryCell(col, row)))
        Return
    g := grids[key]
    Return {id: id, source: source, hwnd: game, focus: focusGeneration, key: key, grid: g
        , tab: g.tab, revision: g.revision, col: col, row: row, start: DllCall("GetTickCount64", "Int64")}
}

InventoryCurrent(req, maxAge)
{
    global session, game, grids, focusGeneration, control
    If (!IsObject(req) || req.cancelled)
        Return 0
    If (game != req.hwnd || !InventoryFocused() || req.focus != focusGeneration)
        Return InventoryCancel(req, 18)
    If (DllCall("GetTickCount64", "Int64") - req.start > maxAge)
        Return InventoryCancel(req, 34)
    If (req.number && (!FileExist(control "\alive") || !InventoryServiceReady()))
        Return InventoryCancel(req, 34)
    If req.free
    {
        MouseGetPos, x, y
        If (InventoryInside() || Abs(x - req.x) > 16 || Abs(y - req.y) > 16)
            Return InventoryCancel(req, 32)
        Return 1
    }
    g := grids[req.key]
    If (session != req.id || !InventoryServiceReady() || g != req.grid || g.paused || g.misses
        || g.tab != req.tab || g.revision != req.revision
        || InventoryCell(col, row) != req.key || col != req.col || row != req.row)
        Return InventoryCancel(req, 32)
    Return 1
}

InventoryCancel(req, code)
{
    req.cancelled := 1
    LinuxObserve(code)
    Return 0
}

InventoryAlt(id, altKey)
{
    global sending
    target := InventoryRequest(id, 4)
    If !IsObject(target)
        Return
    LinuxObserve(2)
    ; Pass Alt through for item details. Wait for release before sending Ctrl+C.
    KeyWait, %altKey%
    target.start := DllCall("GetTickCount64", "Int64")
    LinuxObserve(3)
    If (sending || A_PriorKey != altKey || !InventoryCurrent(target, 250))
        Return LinuxObserve(A_PriorKey != altKey ? 7 : 5)
    folder := LinuxCaptureFolder()
    If (FileExist(folder) && (!FileExist(folder "\overlay") || !InventoryModifiersIdle(folder)))
        Return LinuxObserve(6)
    If (!sending && A_PriorKey = altKey && InventoryCurrent(target, 250))
    {
        LinuxObserve(4)
        InventoryTrace(altKey)
        InventoryCopy(target)
    }
    Else
        LinuxObserve(5)
}

InventoryCtrlDown()
{
    ; The hook's physical flag may outlive a Ctrl+click in Wine.
    Return DllCall("GetAsyncKeyState", "Int", 0x11, "Short") & 0x8000
}

; Normal script shutdown can interrupt a Sleep while the chord is held.
InventoryReleaseCopy(reason := "", code := 0)
{
    global copyC, copyCtrl, copyAlt, copyShift, sending
    If copyC
        SendEvent, {Blind}{SC02E up}
    If copyShift
        SendEvent, {Blind}{RShift up}
    If copyAlt
        SendEvent, {Blind}{RAlt up}
    If copyCtrl
        SendEvent, {Blind}{LControl up}
    copyC := copyCtrl := copyAlt := copyShift := sending := 0
    Return 0
}

InventorySendCopy(req := "")
{
    local
    global game, sending, copyC, copyCtrl, copyAlt, copyShift, managed
    If (managed && (!req.number || InputMask()))
        Return 0
    If (sending || !InventoryServiceReady() || !WinActive("ahk_id " game) || InventoryLeftHeld())
        Return 0
    If (IsObject(req) && (!InventoryCurrent(req, 250) || (req.source = 4 && InventoryModifierKeys())))
        Return 0
    If (DllCall("GetAsyncKeyState", "Int", 0x43, "Short") & 0x8000)
        Return 0
    sending := 1
    copyCtrl := !InventoryCtrlDown()
    Try
    {
        If copyCtrl
            SendEvent, {Blind}{LControl down}
        If req.number
        {
            If (!copyCtrl || InputMask() != 4 || !InputConfirm(req) || InputMask() != 4)
                Return 0
            expected := 4
            If (req.action = "price_alt" || req.action = "price_both")
            {
                copyAlt := 1, expected |= 32
                SendEvent, {Blind}{RAlt down}
            }
            If (req.action = "price_shift" || req.action = "price_both")
            {
                copyShift := 1, expected |= 2
                SendEvent, {Blind}{RShift down}
            }
            If (InputMask() != expected || DllCall("GetTickCount64", "Int64") - req.offered > 250)
                Return 0
        }
        ; A plain C opens Character and closes the merchant.
        If (IsObject(req) && (!InventoryCurrent(req, 250)
            || (req.source = 4 && InventoryModifierKeys() != "{LControl up}")))
            Return 0
        If (!WinActive("ahk_id " game) || InventoryLeftHeld() || !InventoryCtrlDown())
            Return 0
        copyC := 1
        SendEvent, {Blind}{SC02E down}
        Sleep, 35
        Return 1
    }
    Finally
        InventoryReleaseCopy()
}

InventoryCopy(req)
{
    static active := ""
    If IsObject(active)
    {
        ; A physical Ctrl+C still belongs to the player. Its clipboard change
        ; can no longer be attributed to the pending automatic request.
        If (req.source = 10)
            active.cancelled := 1
        Return LinuxObserve(20)
    }
    If !InventoryCurrent(req, 250)
        Return LinuxObserve(11)
    active := req
    Try
    {
        If req.external
            InputExternal(req)
        Else
            InventoryReadCopy(req)
    }
    Finally
        active := ""
}

InventoryReadCopy(req)
{
    key := req.key, g := req.grid, col := req.col, row := req.row
    sendCopy := req.source != 10
    seq := DllCall("GetClipboardSequenceNumber")
    If (sendCopy && !InventorySendCopy(req))
    {
        LinuxObserve(11)
        Return InventoryTrace("copy cancelled before C")
    }
    If sendCopy
        LinuxObserve(12)
    Loop, 35
    {
        Sleep, 12
        If (DllCall("GetClipboardSequenceNumber") != seq)
            Break
    }
    If !InventoryCurrent(req, 850)
        Return
    current := DllCall("GetClipboardSequenceNumber")
    If (current = seq)
    {
        LinuxObserve(13)
        Return InventoryTrace("ERROR no new item " key " " col "," row)
    }
    item := StrReplace(Clipboard, Chr(13))
    If (DllCall("GetClipboardSequenceNumber") != current)
        Return InventoryCancel(req, 33)
    If !RegExMatch(item, "^Item Class: [^\n]+\nRarity: [^\n]+\n")
        Return InventoryTrace("ERROR no English item text " key " " col "," row)
    LinuxObserve(19)
    InputResult(req, "received")
    item := RegExReplace(item, "ims)^Note:.*", "")
    ; Keep a quick copy on the new tab behind its screenshot in the worker queue.
    While (g.pending && InventoryCurrent(req, 1200))
        Sleep, 12
    If !InventoryCurrent(req, 1200)
        Return
    ; Items can move or replace one another without reopening the backpack.
    ; Only capture the grid on an explicit evaluation, never during a drag.
    shot := 0
    If (key = "inventory" && !RegExMatch(item, "^Item Class: (Stackable Currency|Rings|Amulets)\n"))
    {
        If InventoryLeftHeld()
            Return
        shot := LinuxGameBitmap(g.x, g.y, g.w, g.h)
        If (shot <= 0)
            Return InventoryTrace("ERROR inventory grid capture failed")
        If (!InventoryCurrent(req, 1500) || InventoryLeftHeld())
        {
            Gdip_DisposeImage(shot)
            Return
        }
    }
    InventoryQueueFrame(key, g, col, row, item, shot, req)
}

InventoryQueueFrame(key, g, col, row, item := "", shot := 0, req := "")
{
    global session, serial
    action := item = "" ? "remove" : ""
    payload := col " " row
    If !action
        payload := key " " payload " " g.tab Chr(10) item
    file := session "_" action (++serial)
    SplitPath, file, requestId
    ; The .job rename publishes the text and its matching snapshot together.
    If shot
    {
        err := Gdip_SaveBitmapToFile(shot, file ".grid.bmp")
        Gdip_DisposeImage(shot)
        If err
        {
            FileDelete, % file ".grid.bmp"
            Return InventoryTrace("ERROR cannot save grid job=" requestId)
        }
    }
    If (IsObject(req) && !InventoryCurrent(req, 1500))
    {
        FileDelete, % file ".grid.bmp"
        Return
    }
    FileAppend, % payload, % file ".copy", UTF-8-RAW
    If !ErrorLevel
        FileMove, % file ".copy", % file ".job"
    If ErrorLevel
    {
        FileDelete, % file ".copy"
        FileDelete, % file ".grid.bmp"
        Return InventoryTrace("ERROR cannot queue job=" requestId)
    }
    InventoryTrace((action ? action : "copied") " " key " " col "," row " job=" requestId)
    ; Store only scalar fields here. A reference to req would point back to g.
    g.queue.Push({file: file, tab: g.tab, revision: g.revision, start: DllCall("GetTickCount64", "Int64")
        , source: req.source, focus: req.focus, requested: req.requested ? req.requested : req.start})
    SetTimer, InventoryPollFrames, -12
}

; Do not block the mouse hook while the worker redraws multiple items.
InventoryPollFrames()
{
    global grids, game, focusGeneration
    pending := 0
    For key, g in grids
    {
        If !g.queue.Length()
            Continue
        req := g.queue[1], file := req.file
        SplitPath, file, requestId
        age := DllCall("GetTickCount64", "Int64") - req.start
        If !FileExist(file ".bmp")
        {
            If (age < 1200)
            {
                pending := 1
                Continue
            }
            InventoryTrace("ERROR frame timeout job=" requestId)
            If req.source
                LinuxObserve(34)
            g.queue.RemoveAt(1)
            pending := pending || g.queue.Length()
            Continue
        }
        g.queue.RemoveAt(1)
        pending := pending || g.queue.Length()
        If (grids[key] != g || req.tab != g.tab || req.revision != g.revision
            || (req.source && (!InventoryFocused() || req.focus != focusGeneration || g.paused))
            || age >= 1200 || (g.queue.Length() && FileExist(g.queue[1].file ".bmp")))
        {
            FileDelete, % file ".bmp"
            If req.source
                LinuxObserve(age >= 1200 ? 34 : 32)
            Continue
        }
        If g.bitmap
            FileDelete, % g.bitmap
        g.bitmap := file ".bmp"
        If (!g.paused && WinActive("ahk_id " game))
        {
            InventoryShowFrame(key, g)
            If req.source
                LinuxObserve(req.source = 4 ? 40 : req.source = 8 ? 41 : req.source = 9 ? 42 : 43
                    , DllCall("GetTickCount64", "Int64") - req.requested)
            InventoryTrace("frame drawn job=" requestId)
        }
    }
    If pending
        SetTimer, InventoryPollFrames, -12
}

; Wine can leave a hidden layered window visible. Rebuild it from the last
; transparent frame bitmap when the same panel regains focus.
InventoryHidePanel(key, g, pause := 0)
{
    ; A previously pending evaluation cannot belong to a reopened panel.
    g.revision += 1
    If g.view
    {
        FileDelete, % g.view
        g.view := "", g.buttons := ""
    }
    Gui, %key%0:Destroy
    Gui, %key%1:Destroy
    Gui, %key%Badge:Destroy
    If (!pause && g.bitmap)
        FileDelete, % g.bitmap
}

InventoryPublishView(g)
{
    local
    ; Refer to an already published bitmap. No item text crosses this boundary.
    file := g.bitmap
    SplitPath, file, name
    view := g.view, tmp := view ".tmp"
    out := FileOpen(tmp, "w", "UTF-8-RAW")
    If !IsObject(out)
        Return
    out.Write(g.viewHeader (name ? " " name : ""))
    out.Close()
    If (view = g.view && !g.paused)
        FileMove, %tmp%, %view%, 1
}

InventoryBadge(key, g)
{
    folder := LinuxCaptureFolder()
    g.token := DllCall("GetCurrentProcessId") "-" A_TickCount
    If FileExist(folder)
    {
        id := g.token
        g.viewHeader := id " " g.x " " g.y " " g.w " " g.h
        If (key = "inventory")
        {
            g.buttons := folder "\bag-" id
            g.held := !!InventoryLeftHeld()
        }
        g.view := folder "\" key ".panel"
        Return InventoryPublishView(g)
    }
    Gui, %key%Badge:New, -Caption -DPIScale +ToolWindow +AlwaysOnTop +E0x20 +E0x08000000
    Gui, %key%Badge:Color, 101318
    Gui, %key%Badge:Margin, 9, 4
    Gui, %key%Badge:Font, s11 cFFCE78 Bold, Arial
    Gui, %key%Badge:Add, Text,, ALT / M4/5   EVALUATE
    Gui, %key%Badge:Show, % "NA x" (g.x + g.w - 210) " y" (g.y + g.h + 17), %A_ScriptName%
}

InventoryShowFrame(key, g)
{
    If g.view
        Return InventoryPublishView(g)
    old := key g.layer
    g.layer := !g.layer
    name := key g.layer
    Gui, %name%:New, -Caption -DPIScale +ToolWindow +AlwaysOnTop +E0x20 +E0x08000000 +LastFound
    Gui, %name%:Margin, 0, 0
    Gui, %name%:Color, 800080
    Gui, %name%:Add, Pic, x0 y0, % g.bitmap
    WinSet, TransColor, 800080
    Gui, %name%:Show, % "NA x" g.x " y" g.y
    Gui, %old%:Destroy
}
