; Downlink NSIS custom script
; Handles registry and optional Downloads folder cleanup on uninstall.

!macro customInstall
  WriteRegStr HKCU "Software\Downlink" "InstallPath" "$INSTDIR"
!macroend

!macro customUnInstall
  DeleteRegKey HKCU "Software\Downlink"
  MessageBox MB_YESNO|MB_ICONQUESTION \
    "Delete your Downlink downloads and all downloaded files?$\n$\nThis cannot be undone." \
    IDNO skip_downloads
  RMDir /r "$PROFILE\Downloads\Downlink"
  skip_downloads:
    RMDir /r "$APPDATA\Downlink"
    RMDir /r "$LOCALAPPDATA\Downlink"
!macroend
