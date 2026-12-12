'use strict';
const path = require('node:path');
const {build,Platform,Arch} = require('electron-builder');
const {prepareInstallerProgress,installerTemplateRoot} = require('./wizard/installer-progress.cjs');
const templates = prepareInstallerProgress(path.dirname(process.env.AES_INSTALL_OUT));
build({projectDir:__dirname,config:path.join(__dirname,'builder.cjs'),publish:'never',
  targets:Platform.WINDOWS.createTarget(['nsis'],Arch.x64),
  effectiveOptionComputed([defines,commands]){
    defines.YAB_REQUIRE_EARLY_THEME=null;
    defines.YAB_INSTALL_COPY_DEBUG=null;
    commands['!cd']='"'+templates+'"';
    commands['!addincludedir']=['"'+templates+'"','"'+installerTemplateRoot()+'"'];
    return false;
  }
}).catch(e=>{console.error(e);process.exitCode=1;});
