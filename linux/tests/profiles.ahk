; Run only in the disposable app staged by check.sh.
#NoTrayIcon
SetBatchLines, -1
SetWorkingDir, %A_ScriptDir%
If !FileExist("profile-test.tmp")
	ExitApp, 2
Try
{
	EnvGet, observation, EXILE_UI_INPUT_DIR
	If observation
	{
		Check(LinuxObserveInit("ui"), "UI observation mapping")
		For _, code in [28, 27, 29, 22, 27, 30, 27, 31]
			LinuxObserve(code)
	}
	vars := {poe_version: " 2", general: {MultiThreading: 1}, hwnd: {}}, settings := {}
	linuxManaged := 1
	Gui, TestGame:New, +Hwndtarget
	GroupAdd, poe_ahk_window, ahk_id %target%
	GroupAdd, poe_window, ahk_id %target%
	Gui, TestGame:Show, w360 h120, Test game
	WinWaitActive, ahk_id %target%,, 2
	Check(!ErrorLevel, "test game focus")
	vars.hwnd.poe_client := target
	LinuxEscapeRoute()
	Check(!LinuxEscapeCapture(), "ordinary Esc belongs to game")
	Gui, TestPopup:New, +Hwndpopup +ToolWindow
	vars.hwnd.settings := {main: popup}
	Gui, TestPopup:Show, NA w160 h60, Test settings
	LinuxEscapeRoute()
	Check(LinuxEscapeCapture(), "Esc closes visible settings")
	Gui, TestPopup:Hide
	LinuxEscapeRoute()
	Check(!LinuxEscapeCapture(), "hidden settings do not consume Esc")
	Gui, TestPopup:Destroy
	Gui, TestGame:Destroy
	vars.hwnd := {}, linuxManaged := 0
	FileCreateDir, ini
	FileCreateDir, ini 2
	IniWrite, blue, ini\config.ini, settings, theme
	IniWrite, First, ini 2\config.ini, settings, active character
	FileCreateDir, add-ons\Demo
	FileAppend, % "; test", add-ons\Demo\DemoClass.ahk
	vars.addons := {list: {Demo: {enabled: 1, info: {classname: "DemoClass"}}}}
	IniWrite, 1, ini 2\config.ini, features, enable add-ons
	IniWrite, 1, ini 2\config.ini, features, enable map tracker
	IniWrite, 2140, ini 2\map tracker.ini, settings, x-coordinate
	IniWrite, 17, ini 2\map tracker log.ini, first, run
	IniWrite, 1775, ini 2\clone frames.ini, ES, target x-coordinate
	IniWrite, 8, ini 2\leveling guide.ini, progress, pages
	IniWrite, 42, ini 2\leveling tracker.ini, current run, time
	IniWrite, keep, ini 2\future module.ini, options, unknown
	FileCreateDir, cheat-sheets 2\custom
	IniWrite, % "2,2", cheat-sheets 2\custom\info.ini, UI, position
	FileCreateDir, img\Recognition (1440p)\GUI
	FileAppend, test, img\Recognition (1440p)\GUI\check.bmp
	Profiles_Init()
	Check(vars.iniDir = "ini 2" && !vars.hasProfiles, "legacy directory")
	Check(Profiles_Validate("", "") = "invalid", "empty name")
	Check(Profiles_Validate("deFaUlt", "Test") = "duplicate", "duplicate name")
	Check(Profiles_Validate("Test", "a|b") = "character", "character validation")
	second := Profiles_Create("Карты / 1", "Второй")
	Check(second = "ini 2\profiles\p1", "generated directory")
	Profiles_Select(second)
	Check(InStr(LLK_FileRead("add-ons\loader 2"), "DemoClass.ahk"), "copied add-on selection")
	Check(vars.iniDir = "ini 2", "outgoing session stays on first profile")
	IniWrite, 55, % vars.iniDir "\leveling tracker.ini", current run, time
	Profiles_Init()
	Check(vars.iniDir = second && vars.profileName = "Карты / 1", "selection persists")
	Check(Profiles_List().Length() = 2 && Profiles_List()[2].character = "Второй", "character")
	Check(Profiles_ForCharacter("first") = vars.iniBase, "existing character")
	Check(Profiles_ForCharacter("Unknown") = "", "unbound character")
	Check(LLK_IniRead(vars.uiConfig, "settings", "theme") = "blue", "legacy theme")
	Check(LLK_IniRead(second "\config.ini", "features", "enable map tracker") = 1, "module toggle")
	Check(LLK_IniRead(second "\future module.ini", "options", "unknown") = "keep", "unknown options")
	Check(!FileExist(second "\map tracker log.ini"), "map history")
	Check(LLK_IniRead(second "\leveling guide.ini", "progress", "pages") = 0, "new character progress")
	Check(LLK_IniRead(second "\leveling tracker.ini", "current run", "time") = "", "timer")
	Check(LLK_IniRead(vars.sheetsDir "\custom\info.ini", "UI", "position") = "2,2", "cheat sheet")
	Check(FileExist(vars.profileRoot "img\Recognition (1440p)\GUI\check.bmp"), "calibration")
	IniWrite, 0, % vars.iniDir "\config.ini", features, enable map tracker
	vars.addons.list.Demo.enabled := 0
	FileDelete, add-ons\loader 2
	IniWrite, 300, % vars.iniDir "\map tracker.ini", settings, x-coordinate
	IniWrite, 900, % vars.iniDir "\clone frames.ini", ES, target x-coordinate
	Init_cloneframes()
	Check(vars.cloneframes.list.ES.xTarget = 900, "new frame")
	third := Profiles_Create("Third", "Third")
	Check(LLK_IniRead(third "\map tracker.ini", "settings", "x-coordinate") = 300, "copy current profile")
	Check(FileExist(third "\img\Recognition (1440p)\GUI\check.bmp"), "copy named calibration")
	Profiles_Select(vars.iniBase)
	Check(InStr(LLK_FileRead("add-ons\loader 2"), "DemoClass.ahk"), "restored add-on selection")
	vars.addons.list.Demo.enabled := 1
	Profiles_Init()
	Init_cloneframes()
	Check(vars.cloneframes.list.ES.xTarget = 1775, "original frame")
	Check(LLK_IniRead(vars.iniDir "\map tracker.ini", "settings", "x-coordinate") = 2140, "original position")
	Check(LLK_IniRead(vars.iniDir "\config.ini", "features", "enable map tracker") = 1, "original toggle")
	Check(LLK_IniRead(vars.iniDir "\leveling tracker.ini", "current run", "time") = 55, "original timer")
	Profiles_Select(second)
	Check(!LLK_FileRead("add-ons\loader 2"), "inactive add-on")
	vars.addons.list.Demo.enabled := 0
	Profiles_Init()
	Check(LLK_IniRead(vars.iniDir "\config.ini", "features", "enable map tracker") = 0, "saved change")
	token := Gdip_Startup(1)
	CheckFavours()
	vars.settings := {x_anchor: 10, ySelection: 20, spacing: 6, cEnabled: "Lime"}
	vars.hwnd.settings := {GUI_name: "TestProfile"}
	vars.lang := Lang_Load("english\UI.txt")
	settings.general := {character: "Второй", fWidth: 10, fSize: 12, fHeight: 18, cButtons: "404040", cButtons2: "646464", cDisabled: "808080"}
	settings.features := {inventory: 1, favours: 1}
	Gui, TestProfile:New, -DPIScale +ToolWindow
	Settings_profiles()
	controls := vars.hwnd.settings
	Check(LLK_ControlGet(controls.activeName) = vars.profileName, "active profile field")
	Check(LLK_ControlGet(controls.activeCharacter) = "Второй", "character field")
	Check(vars.settings.profiles[LLK_ControlGet(controls.profileList)].dir = second, "dropdown selection")
	Check(LLK_HasVal(controls, controls.switchProfile) = "switchProfile", "switch button")
	Gui, TestProfile:Destroy
	CheckEvaluation()
	Gdip_Shutdown(token)
	IniWrite, First, % third "\config.ini", settings, active character
	Check(Profiles_ForCharacter("first") = "multiple", "ambiguous character")
	Profiles_Select(vars.iniBase, "general")
	Check(LLK_IniRead("ini 2\config.ini", "versions", "reload settings") = "general", "reopen general")
	vars.poe_version := ""
	Profiles_Init()
	Check(vars.iniDir = "ini" && !vars.hasProfiles, "game isolation")
	IniWrite, ..\other, ini 2\profiles\selection.ini, profiles, active
	Check(Profiles_ActiveDir("ini 2") = "ini 2", "invalid selection")
	IniWrite, p404, ini 2\profiles\selection.ini, profiles, active
	Check(Profiles_ActiveDir("ini 2") = "ini 2", "missing profile")
}
Catch err
{
	FileAppend, % "FAIL " err.File " line " err.Line " " err.Message " " err.Extra, **
	ExitApp, 1
}
FileAppend, profile tests OK, *
ExitApp, 0

Check(ok, reason)
{
	If !ok
		Throw Exception(reason, -1)
}

CheckEvaluation()
{
	global vars, settings
	settings.features.inventoryHideout := 1
	vars.log := {file_location: "Client.txt", areaID: "HideoutMaze"}
	Check(LinuxInventoryInHideout(), "hideout detected")
	; Receive the worker messages on the test script's own hidden window.
	DetectHiddenWindows, On
	WinSetTitle, ahk_id %A_ScriptHwnd%,, linux-inventory.ahk - AutoHotkey
	OnMessage(0x8003, "CheckAreaMessage")
	LinuxInventorySync()
	Sleep, 50
	Check(vars.testArea = 1, "signal hideout entry")
	For _, id in ["", "login", "G1_town", "MapMausoleum", "MapHideoutShrine_Claimable"]
	{
		vars.log.areaID := id
		Check(!LinuxInventoryInHideout(), "do not auto-arm in " id)
	}
	LinuxInventorySync()
	Sleep, 50
	Check(vars.testArea = 0, "signal hideout exit")
	OnMessage(0x8003, "")
	DetectHiddenWindows, Off
	vars.log.areaID := "HideoutShoreline"
	vars.hwnd.settings := {GUI_name: "TestEvaluation"}
	Gui, TestEvaluation:New, -DPIScale +ToolWindow
	Settings_menu2("evaluation")
	controls := vars.hwnd.settings
	Check(controls.enable && controls.autoHideout && Lang_Trans("ms_evaluation"), "evaluation controls")
	Check(LinuxEvaluationToggle(controls.autoHideout) && !LinuxInventoryInHideout(), "manual mode")
	Check(LLK_IniRead(vars.iniDir "\config.ini", "features", "inventory in hideout") = 0, "save auto toggle")
	Check(LinuxEvaluationToggle(controls.autoHideout) && LinuxInventoryInHideout(), "auto mode")
	Check(LinuxEvaluationToggle(controls.enable) && !LinuxInventoryInHideout(), "disable evaluation")
	Check(LLK_IniRead(vars.iniDir "\config.ini", "features", "enable inventory") = 0, "shared profile toggle")
	Check(LLK_IniRead(vars.iniBase "\config.ini", "features", "enable inventory") = "", "other profile unchanged")
	Check(LinuxEvaluationToggle(controls.enable) && LinuxInventoryInHideout(), "restore evaluation")
	vars.log.file_location := ""
	Check(!LinuxInventoryInHideout(), "missing log")
	Gui, TestEvaluation:Destroy
}

CheckAreaMessage(value)
{
	global vars
	vars.testArea := value
	Return 0
}

CheckFavours()
{
	global vars
	Check(!LinuxClickReleased(0, 1), "idle mouse")
	Check(!LinuxClickReleased(1, 1), "press starts a click")
	Check(!LinuxClickReleased(1, 1), "drag does not trigger a scan")
	Check(LinuxClickReleased(0, 1), "release triggers a scan")
	Check(!LinuxClickReleased(0, 1), "release fires only once")
	LinuxClickReleased(1, 0)
	LinuxClickReleased(1, 1)
	Check(!LinuxClickReleased(0, 1), "ignore clicks started outside the game")
	LinuxClickReleased(1, 1)
	LinuxClickReleased(1, 0)
	Check(!LinuxClickReleased(0, 1), "focus loss cancels a click")
	Check(LinuxFavoursAction(1587, 294) = "toggle", "hourglass keeps prices")
	Check(LinuxFavoursAction(1277, 1178) = "confirm", "Defer Item keeps prices")
	Check(LinuxFavoursAction(956, 294) = "scan", "reroll refreshes rewards")
	vars.favours := {path:"test-favours", layer:0}
	FileAppend, test, test-favours.scan
	FileAppend, test, test-favours.view.bmp
	FileAppend, test, test-favours-1.item
	For _, action in ["toggle", "confirm", "toggle", "toggle", "escape"]
	{
		LinuxFavoursQueue(action)
		Check(vars.favours.path = "test-favours" && FileExist("test-favours.scan"), "keep scan on " action)
		Check(FileExist("test-favours.view.bmp"), "keep price labels on " action)
		Check(FileExist("test-favours-1.item"), "keep pending Ctrl+C on " action)
	}
	LinuxFavoursQueue("scan")
	Check(!vars.favours.path && !FileExist("test-favours.scan"), "discard scan on reroll")
	LinuxFavoursQueue("confirm")
	Check(vars.favoursPending.recover && !vars.favours.path, "recover missing scan on confirmation")
	LinuxFavoursQueue("toggle")
	Check(vars.favoursPending.recover && !vars.favours.path, "recover a lost overlay")
	LinuxFavoursClose()
	Check(!vars.favoursPending, "cancel pending recovery")
	title := Gdip_CreateBitmap(788, 108)
	Check(!LinuxFavoursTitleMatches(title), "blank title")
	; The three controls outside the title can change on hover.
	For _, p in [[1165,204,0xc5af73],[1175,183,0x836029],[1275,198,0x152115]
		, [1290,227,0xa3874f],[1305,220,0xbea164],[1330,189,0xa4894e]
		, [1370,190,0xbea468],[1215,201,0x152115],[1296,199,0x152115]]
		Gdip_SetPixel(title, p.1 - 920, p.2 - 180, 0xff000000 | p.3)
	Check(LinuxFavoursTitleMatches(title), "Defer title")
	Gdip_SetPixel(title, 245, 24, 0xffffffbc)
	Check(!LinuxFavoursTitleMatches(title), "do not mix title palettes")
	For _, p in [[1165,204,0xfffeb3],[1175,183,0xcc9844],[1290,227,0xfbd27e]
		, [1305,220,0xfff69f],[1330,189,0xfdd47d],[1370,190,0xfff6a3]]
		Gdip_SetPixel(title, p.1 - 920, p.2 - 180, 0xff000000 | p.3)
	Check(LinuxFavoursTitleMatches(title), "normal title after Defer Item")
	Gdip_DisposeImage(title)
	edge := Gdip_CreateBitmap(1, 501)
	Check(!LinuxFavoursDeferBorder(edge), "ordinary grid")
	For _, p in [[0,0xc11937],[115,0xbd1834],[267,0xc61837]]
		Gdip_SetPixel(edge, 0, p.1, 0xff000000 | p.2)
	Check(LinuxFavoursDeferBorder(edge), "Defer grid with partial tooltip")
	Gdip_DisposeImage(edge)
}

#Include Exile UI.ahk
