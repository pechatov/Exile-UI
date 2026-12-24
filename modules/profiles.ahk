Profiles_Init()
{
	local
	global vars

	; Keep these paths fixed until reload. Exit still saves the outgoing run and map.
	vars.iniBase := "ini" vars.poe_version
	vars.iniDir := Profiles_ActiveDir(vars.iniBase)
	vars.profileRoot := (vars.iniDir = vars.iniBase ? "" : vars.iniDir "\")
	vars.sheetsDir := vars.profileRoot "cheat-sheets" vars.poe_version
	vars.uiConfig := (vars.profileRoot ? vars.iniDir : "ini") "\config.ini"
	vars.profileName := LLK_IniRead(vars.iniDir "\config.ini", "ui profile", "name", "Default")
	vars.hasProfiles := (vars.profileRoot != "" || Profiles_List().Length() > 1)
}

Profiles_List()
{
	local
	global vars

	dirs := [vars.iniBase], profiles := []
	Loop, Files, % vars.iniBase "\profiles\p*", D
		If RegExMatch(A_LoopFileName, "^p[1-9][0-9]*$") && FileExist(A_LoopFilePath "\config.ini")
			dirs.Push(A_LoopFilePath)
	For _, dir in dirs
	{
		file := dir "\config.ini"
		name := LLK_IniRead(file, "ui profile", "name", dir = vars.iniBase ? "Default" : SubStr(dir, InStr(dir, "\",, 0) + 1))
		profiles.Push({dir: dir, name: name, character: LLK_IniRead(file, "settings", "active character")})
	}
	Return profiles
}

Profiles_ForCharacter(character)
{
	local
	If (character = "")
		Return ""
	For _, profile in Profiles_List()
		If (profile.character = character)
		{
			If match
				Return "multiple"
			match := profile.dir
		}
	Return match
}

Profiles_Validate(name, character, current := "")
{
	local
	If (name = "" || StrLen(name) > 32 || RegExMatch(name, "[|""\x00-\x1f]"))
		Return "invalid"
	If (character != "" && !RegExMatch(character, "^[\p{L}\p{M}\p{N}_-]{1,32}$"))
		Return "character"
	For _, profile in Profiles_List()
		If (profile.dir != current && profile.name = name)
			Return "duplicate"
	Return ""
}

Profiles_CopyFolder(source, dest)
{
	local
	FileCreateDir, % SubStr(dest, 1, InStr(dest, "\",, 0) - 1)
	FileCopyDir, %source%, %dest%
	If ErrorLevel
		Throw Exception("Could not copy " source)
}

Profiles_Create(name, character)
{
	local
	global vars

	If (error := Profiles_Validate(name, character))
		Throw Exception(error)
	parent := vars.iniBase "\profiles"
	Loop
	{
		dir := parent "\p" A_Index, stage := dir ".tmp"
		If !FileExist(dir) && !FileExist(stage)
			Break
	}
	FileCreateDir, %stage%
	If ErrorLevel
		Throw Exception("Could not create " stage)
	Try
	{
		; Copy only settings, never the profiles subdirectory or another character's history.
		Loop, Files, % vars.iniDir "\*.ini"
		{
			If (A_LoopFileName = "map tracker log.ini" || A_LoopFileName = "vaal street log.ini")
				Continue
			FileCopy, % A_LoopFilePath, % stage "\" A_LoopFileName
			If ErrorLevel
				Throw Exception("Could not copy " A_LoopFileName)
		}
		config := stage "\config.ini"
		If !FileExist(config)
			Throw Exception("Missing config.ini")
		Loop, Files, % vars.sheetsDir "\*", D
			If !InStr(A_LoopFileName, "[sample]")
				Profiles_CopyFolder(A_LoopFilePath, stage "\cheat-sheets" vars.poe_version "\" A_LoopFileName)
		For _, pattern in ["img\Recognition (*)", "img\GUI\skill-tree*"]
			Loop, Files, % vars.profileRoot pattern, D
				Profiles_CopyFolder(A_LoopFilePath, stage "\" SubStr(A_LoopFilePath, StrLen(vars.profileRoot) + 1))

		If !vars.profileRoot && vars.poe_version
			For _, key in ["rounded corners", "theme", "custom color 1", "custom color 2", "fill panels", "high contrast", "animations"]
				If ((value := LLK_IniRead(vars.uiConfig, "settings", key)) != "")
					IniWrite, %value%, %config%, settings, %key%
		If (character != LLK_IniRead(config, "settings", "active character"))
		{
			IniWrite, % "", %config%, settings, active build
			tracker := stage "\leveling tracker.ini", slot := LLK_IniRead(tracker, "settings", "profile")
			guide := stage "\leveling guide" slot ".ini"
			If RegExMatch(slot, "^[0-9]*$") && FileExist(guide)
			{
				IniWrite, %character%, %guide%, info, character
				IniWrite, 0, %guide%, progress, pages
			}
			If FileExist(tracker)
				IniDelete, %tracker%, % "current run" slot
		}
		IniWrite, %character%, %config%, settings, active character
		IniWrite, %name%, %config%, ui profile, name
		Profiles_SaveAddons(config)
		FileMoveDir, %stage%, %dir%, R
		If ErrorLevel
			Throw Exception("Could not finish " dir)
	}
	Catch err
	{
		FileRemoveDir, %stage%, 1
		Throw err
	}
	Return dir
}

; AHK resolves #Include before startup. Save only names and build the next
; loader from installed add-ons before reloading the overlay.
Profiles_SaveAddons(config)
{
	local
	global vars
	If !vars.addons.list.Count()
		Return
	names := "|"
	For name, addon in vars.addons.list
		If addon.enabled
			names .= name "|"
	IniWrite, %names%, %config%, ui profile, addons
}

Profiles_LoadAddons(config)
{
	local
	global vars
	If !vars.addons.list.Count()
		Return
	loader := "add-ons\loader" vars.poe_version
	names := LLK_IniRead(config, "ui profile", "addons")
	If LLK_IniRead(config, "features", "enable add-ons")
		For name, addon in vars.addons.list
		{
			class := addon.info.classname, path := "add-ons\" name "\" class ".ahk"
			If InStr(names, "|" name "|") && RegExMatch(class, "^\w+$") && FileExist(path)
				dump .= (dump ? "`n" : "") "#Include " path
		}
	If (FileExist(loader) ? LLK_FileRead(loader, 1) = dump : dump = "")
		Return
	file := FileOpen(loader ".tmp", "w", "UTF-8-RAW")
	If !file || (dump != "" && !file.Write(dump))
		Throw Exception("Could not write add-on loader")
	file.Close()
	FileMove, % loader ".tmp", %loader%, 1
	If ErrorLevel
		Throw Exception("Could not replace add-on loader")
}

Profiles_Select(dir, section := "")
{
	local
	global vars

	parent := vars.iniBase "\profiles"
	SplitPath, dir, id, folder
	If (dir = vars.iniBase)
		id := "default"
	Else If (folder != parent || !RegExMatch(id, "^p[1-9][0-9]*$"))
		Throw Exception("Invalid profile")
	If !FileExist(dir "\config.ini")
		Throw Exception("Missing profile")
	If section
		IniWrite, %section%, % dir "\config.ini", versions, reload settings
	If (dir = vars.iniDir)
		Return
	IniWrite, %id%, % parent "\selection.tmp", profiles, active
	Profiles_SaveAddons(vars.iniDir "\config.ini")
	Profiles_LoadAddons(dir "\config.ini")
	Try
	{
		FileMove, % parent "\selection.tmp", % parent "\selection.ini", 1
		If ErrorLevel
			Throw Exception("Could not switch profile")
	}
	Catch err
	{
		Profiles_LoadAddons(vars.iniDir "\config.ini")
		Throw err
	}
}

Profiles_Switch(dir, section)
{
	Try Profiles_Select(dir, section)
	Catch err
	{
		LLK_Log("Profiles: " err.Message)
		Return LLK_ToolTip(Lang_Trans("m_profiles_error"), 3,,,, "Red")
	}
	LLK_Restart()
}

Settings_profiles()
{
	local
	global vars, settings

	gui := vars.hwnd.settings.GUI_name, x := vars.settings.x_anchor, gap := vars.settings.spacing
	width := settings.general.fWidth * 25, color := settings.general.cButtons, slop := settings.general.slop
	profiles := vars.settings.profiles := Profiles_List()
	For index, profile in profiles
	{
		If (profile.dir = vars.iniDir)
			active := index
		label := profile.name (profile.character != "" ? "  (" profile.character ")" : "")
		items .= (index > 1 ? "|" : "") StrReplace(label, "|", "/")
	}

	Gui, %gui%: Add, DropDownList, % "Section x" x " y" vars.settings.ySelection " w" width*2 " cBlack r8 AltSubmit Choose" active " HWNDhwnd", % items
	vars.hwnd.settings.profileList := hwnd
	Gui_Label(gui, "Section xs y+" gap " gSettings_profiles2", " " Lang_Trans("m_profiles_switch") " ",, "hwnd.settings.switchProfile", slop,,, color)
	Gui_Label(gui, "ys gSettings_profiles2", " " Lang_Trans("m_profiles_archive") " ",, "hwnd.settings.archiveProfile", slop,,, color)
	Gui, %gui%: Font, % "s" settings.general.fSize - 2
	Gui, %gui%: Add, Text, xs BackgroundTrans, % Lang_Trans("m_profiles_hint")
	For _, mode in ["active", "copy"]
	{
		Gui, %gui%: Font, % "bold underline s" settings.general.fSize
		Gui, %gui%: Add, Text, % "Section xs y+" gap*2 " BackgroundTrans", % Lang_Trans("m_profiles_" mode)
		Gui, %gui%: Font, norm
		Gui, %gui%: Add, Text, % "Section xs w" width " BackgroundTrans", % Lang_Trans("global_name",,, 1)
		Gui, %gui%: Add, Text, ys BackgroundTrans, % Lang_Trans("m_general_character")
		Gui, %gui%: Add, Edit, % "Section xs w" width " cBlack Limit32 HWNDhwnd", % (mode = "active" ? vars.profileName : "")
		vars.hwnd.settings[mode "Name"] := hwnd
		Gui, %gui%: Add, Edit, % "ys w" width " cBlack Limit32 HWNDhwnd", % (mode = "active" ? settings.general.character : "")
		vars.hwnd.settings[mode "Character"] := hwnd
		Gui_Label(gui, "Section xs y+" gap " gSettings_profiles2", " " Lang_Trans(mode = "active" ? "global_save" : "m_profiles_create") " ",, "hwnd.settings." mode, slop,,, color)
	}
	If vars.poe_version
	{
		Gui, %gui%: Font, bold underline
		Gui, %gui%: Add, Text, % "Section xs y+" gap*2 " BackgroundTrans", % Lang_Trans("m_profiles_linux")
		Gui, %gui%: Font, norm
		Gui_Label(gui, "Section xs gSettings_profiles2", " Favours (F4) ",, "hwnd.settings.favours", slop,,, color, settings.features.favours)
		Gui_Label(gui, "ys gSettings_profiles2", " Inventory (I / F6) ",, "hwnd.settings.inventory", slop,,, color, settings.features.inventory)
	}
}

Settings_profiles2(cHWND)
{
	local
	global vars, settings

	KeyWait, LButton
	controls := vars.hwnd.settings, action := LLK_HasVal(controls, cHWND)
	config := vars.iniDir "\config.ini", target := vars.iniDir
	Try
	{
		If (action = "switchProfile" || action = "archiveProfile")
		{
			profile := vars.settings.profiles[LLK_ControlGet(controls.profileList)]
			If !IsObject(profile)
				Return
			target := profile.dir
			If (action = "archiveProfile")
			{
				If (target = vars.iniBase || target = vars.iniDir)
					Return LLK_ToolTip(Lang_Trans("m_profiles_protected"), 3,,,, "Yellow")
				If !Gui_MsgBox("archive profile",, [StrReplace(profile.name, "&", "&&"), Lang_Trans("m_profiles_confirm")],, ["yes", "no"])
					Return
				FileMoveDir, %target%, % target ".archived-" A_Now, R
				If ErrorLevel
					Throw Exception("Could not archive profile")
				Profiles_Init()
				Return Settings_menu("profiles")
			}
			If (target = vars.iniDir)
				Return
		}
		Else If (action = "favours" || action = "inventory")
		{
			IniWrite, % !settings.features[action], %config%, features, % "enable " action
		}
		Else If (action = "active" || action = "copy")
		{
			name := Trim(LLK_ControlGet(controls[action "Name"]))
			character := Trim(LLK_ControlGet(controls[action "Character"]))
			If (error := Profiles_Validate(name, character, action = "active" ? vars.iniDir : ""))
				Return LLK_ToolTip(Lang_Trans("m_profiles_" error), 3,,,, "Red")
			If (action = "copy")
				target := Profiles_Create(name, character)
			Else
			{
				IniWrite, %name%, %config%, ui profile, name
				If (character = settings.general.character)
				{
					vars.profileName := name
					Return Settings_menu("profiles")
				}
				IniWrite, %character%, %config%, settings, active character
				IniWrite, % "", %config%, settings, active build
			}
		}
		Else Return
		Profiles_Switch(target, "profiles")
	}
	Catch err
	{
		LLK_Log("Profiles: " err.Message)
		LLK_ToolTip(Lang_Trans("m_profiles_error"), 3,,,, "Red")
	}
}
