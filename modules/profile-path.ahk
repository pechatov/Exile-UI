; The original directory remains the default. Only generated IDs become paths.
Profiles_ActiveDir(base)
{
	local
	IniRead, id, % base "\profiles\selection.ini", profiles, active, default
	If RegExMatch(id, "^p[1-9][0-9]*$") && FileExist(base "\profiles\" id "\config.ini")
		Return base "\profiles\" id
	Return base
}
