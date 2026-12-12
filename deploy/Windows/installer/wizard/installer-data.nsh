; Run after scope elevation and before invoking the previous uninstaller.
!macro yabRequireWritableInstallDirectory
  Push $R0
  Push $R1
  ClearErrors
  CreateDirectory "$INSTDIR"
  System::Call 'kernel32::GetFileAttributesW(w "$INSTDIR") i.R0'
  StrCpy $R1 -1
  ${if} $R0 != -1
    IntOp $R0 $R0 & 0x10
    ${if} $R0 != 0
      ; Request FILE_ADD_FILE and FILE_ADD_SUBDIRECTORY on the directory itself.
      System::Call 'kernel32::CreateFileW(w "$INSTDIR", i 6, i 7, p 0, i 3, i 0x02000000, p 0) p.R1'
    ${endif}
  ${endif}
  ${if} $R1 P= -1
    DetailPrint "$(yabDirectoryNotWritable)"
    Call yabInitTheme
    MessageBox MB_OK|MB_ICONEXCLAMATION "$(yabDirectoryNotWritable)" /SD IDOK
    SetErrorLevel 2
    Quit
  ${endif}
  System::Call 'kernel32::CloseHandle(p R1)'
  Pop $R1
  Pop $R0
  ClearErrors
!macroend
