; The desktop updater passes its own installation directory as /D. Resolve
; that directory against the registry in each process, including after UAC.
!ifdef isForceRun
  !ifndef BUILD_UNINSTALLER
    Var yabUpdateProgress

    ; Let the builder skip scope selection and perform its normal elevation.
    !macro customInstallMode
      ${if} $yabUpdateProgress == 1
        ${if} $installMode == "all"
          StrCpy $isForceMachineInstall 1
        ${else}
          StrCpy $isForceCurrentInstall 1
        ${endif}
      ${endif}
    !macroend

    !macro yabBindUpdateFinish
      !define MUI_PAGE_CUSTOMFUNCTION_PRE yabUpdateFinishPre
      Function yabUpdateFinishPre
        ${if} $yabUpdateProgress == 1
          Abort
        ${endif}
      FunctionEnd
    !macroend
  !endif
!endif

!macro yabSelectUpdateScope
  ${if} ${isUpdated}
    !ifdef isForceRun
      ${ifNot} ${Silent}
      ${andIfNot} ${isForceRun}
        Goto yab_update_scope_done
      ${endif}
    !else
      ${ifNot} ${Silent}
        Goto yab_update_scope_done
      ${endif}
    !endif
    Push $R0
    !insertmacro GetDParameter $R0
    !ifdef isForceRun
      ${if} $R0 != ""
      ${andIf} ${isForceRun}
        ; Released desktop versions request /S together with --force-run.
        ; Show progress for that same app-driven invocation on the new installer.
        StrCpy $yabUpdateProgress 1
        SetSilent normal
      ${endif}
    !endif
    ${if} $R0 == ""
      ; Older launchers may omit /D. Only one registered scope is unambiguous.
      ${if} $perUserInstallationFolder == ""
        StrCpy $R0 $perMachineInstallationFolder
      ${elseIf} $perMachineInstallationFolder == ""
        StrCpy $R0 $perUserInstallationFolder
      ${endif}
    ${endif}
    ${if} $R0 != ""
    ${andIf} $R0 == $perMachineInstallationFolder
    ${andIf} $R0 != $perUserInstallationFolder
      StrCpy $installMode "all"
      StrCpy $hasPerMachineInstallation "1"
      SetShellVarContext all
      StrCpy $INSTDIR $perMachineInstallationFolder
    ${elseIf} $R0 != ""
    ${andIf} $R0 == $perUserInstallationFolder
    ${andIf} $R0 != $perMachineInstallationFolder
    ${andIfNot} ${UAC_IsInnerInstance}
      ; The builder uses the machine flag to request elevation in silent mode.
      StrCpy $installMode "CurrentUser"
      StrCpy $hasPerMachineInstallation "0"
      SetShellVarContext current
      StrCpy $INSTDIR $perUserInstallationFolder
    ${else}
      DetailPrint "Update destination does not identify one registered installation: $R0"
      !ifdef isForceRun
        ${if} $yabUpdateProgress == 1
          MessageBox MB_OK|MB_ICONEXCLAMATION "$(yabUnregisteredUpdate)"
        ${endif}
      !endif
      SetErrorLevel 2
      Quit
    ${endif}
    Pop $R0
  ${endif}
  yab_update_scope_done:
!macroend
