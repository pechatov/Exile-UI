LinuxCaptureFolder()
{
    EnvGet, spool, EXILE_UI_OCR
    Return spool ? spool "\favours\wayland" : ""
}

LinuxGameBitmap(x, y, w, h, region := "")
{
    local
    static serial := 0
    folder := LinuxCaptureFolder()
    If !FileExist(folder)
        Return Gdip_BitmapFromScreen(x "|" y "|" w "|" h)
    If !FileExist(folder "\overlay")
        Return 0

    If (region = "")
        region := "rect_" Round(x) "_" Round(y) "_" Round(w) "_" Round(h)
    ; The host captures just this region. A late reply cannot satisfy a new click.
    path := folder "\" DllCall("GetCurrentProcessId") "-" A_TickCount "-" ++serial "-" region
    FileAppend,, % path ".grab"
    If ErrorLevel
        Return 0
    start := A_TickCount
    While !FileExist(path ".bmp") && A_TickCount - start < 750
        Sleep, 10
    FileDelete, % path ".grab"
    FileGetSize, bytes, % path ".bmp"
    bmp := bytes ? Gdip_CreateBitmapFromFile(path ".bmp") : 0
    If (bmp > 0)
    {
        If (Gdip_GetImageWidth(bmp) = w && Gdip_GetImageHeight(bmp) = h)
            copy := Gdip_CloneBitmapArea(bmp, 0, 0, w, h)
        Gdip_DisposeImage(bmp)
    }
    FileDelete, % path ".bmp"
    Return copy ? copy : 0
}
