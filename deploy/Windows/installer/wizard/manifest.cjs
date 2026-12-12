'use strict';
const fs=require('node:fs'), path=require('node:path');
function packagedDirectories(root, relative = '') {
  const directories = [];
  for (const entry of fs.readdirSync(path.join(root, relative), { withFileTypes: true })) {
    if (!entry.isDirectory()) continue;
    const child = path.join(relative, entry.name);
    directories.push(...packagedDirectories(root, child), child);
  }
  return directories;
}

module.exports=function writeRemovalManifest(context,file){
    const entries = fs.readdirSync(context.appOutDir, { withFileTypes: true });
    for (const entry of entries) {
      if (!/^[\w. -]+$/.test(entry.name) || ['config', 'data', '.yab-data-owner'].includes(entry.name.toLowerCase())) {
        throw new Error(`安装文件清单包含非预期路径：${entry.name}`);
      }
    }
    const lines = ['!include "'+path.join(__dirname,'installer.nsh')+'"',
      '!macro yabRestoreAndAbort', '  Push ""', '  Call un.restoreFiles', '  Pop $R0',
      '  Abort "Unable to update files. Close AutoEpicSeven and try again."', '!macroend',
      '!macro customRemoveFiles', '  ${if} ${isUpdated}', '    CreateDirectory "$PLUGINSDIR\\old-install"'];
    for (const entry of entries) {
      if (entry.isDirectory()) {
        lines.push(`    CreateDirectory "$PLUGINSDIR\\old-install\\${entry.name}"`,
          `    Push "\\${entry.name}"`, '    Call un.atomicRMDir', '    Pop $R0',
          '    ${if} $R0 != 0', '      !insertmacro yabRestoreAndAbort', '    ${endif}');
      } else {
        lines.push('    ClearErrors', `    IfFileExists "$INSTDIR\\${entry.name}" 0 +2`,
          `    Rename "$INSTDIR\\${entry.name}" "$PLUGINSDIR\\old-install\\${entry.name}"`,
          '    ${if} ${Errors}', '      !insertmacro yabRestoreAndAbort', '    ${endif}');
      }
    }
    lines.push('  ${endif}', '  SetOutPath "$TEMP"');
    for (const entry of entries) {
      lines.push(`  ${entry.isDirectory() ? 'RMDir /r' : 'Delete'} "$INSTDIR\\${entry.name}"`);
    }
    // The installer writes this icon after packing, outside the application
    // manifest. It belongs to the installation, not the user's retained data.
    lines.push('  !ifdef UNINSTALLER_ICON', '    Delete "$INSTDIR\\uninstallerIcon.ico"', '  !endif',
      '  Delete "$INSTDIR\\${UNINSTALL_FILENAME}"', '  RMDir "$INSTDIR"', '  ClearErrors', '!macroend', '');
    lines.push('!macro yabRemoveEmptyProgramDirectories');
    for (const directory of packagedDirectories(context.appOutDir)) {
      // Escape literal dollar signs rather than interpreting them as variables.
      const target = directory.split(path.sep).join('\\').split('$').join('$$');
      lines.push(`  RMDir "$INSTDIR\\${target}"`);
    }
    lines.push('!macroend', '');

fs.writeFileSync(file,lines.join('\r\n'));
};
