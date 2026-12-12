'use strict';
const fs = require('node:fs/promises');
const { createReadStream } = require('node:fs');
const path = require('node:path');
const { createHash, randomUUID } = require('node:crypto');
const { execFile } = require('node:child_process');
const { Transform } = require('node:stream');
const { pipeline } = require('node:stream/promises');
const run = require('node:util').promisify(execFile);

async function sha(file, onBytes = () => {}) {
  const hash = createHash('sha256');
  for await (const chunk of createReadStream(file)) {
    hash.update(chunk);
    onBytes(chunk.length);
  }
  return hash.digest('hex');
}
async function ready(parent, key, materialize) {
  const dest = path.join(parent, key);
  try {
    if ((await fs.readFile(path.join(dest, '.aes-ready'), 'utf8')) === key) return dest;
    throw Error('运行目录标记不一致：' + dest);
  } catch (err) { if (err.code !== 'ENOENT') throw err; }
  await fs.mkdir(parent, { recursive: true });
  const stage = await fs.mkdtemp(path.join(parent, '.preparing-'));
  await materialize(stage);
  await fs.writeFile(path.join(stage, '.aes-ready'), key, {flag:'wx'});
  await fs.rename(stage, dest);
  return dest;
}
async function prepare(payload, dataRoot, status = () => {}) {
  const m = JSON.parse(await fs.readFile(path.join(payload, 'bundle.json'), 'utf8'));
  for (const k of ['runtime', 'game', 'desktop', 'requirements', 'launcher']) {
    if (!/^[0-9a-f]{64}$/.test(m[k])) throw Error('安装清单无效：' + k);
  }
  async function verified(name, digest, onBytes) {
    const file = path.join(payload, name);
    if (await sha(file, onBytes) !== digest) throw Error('文件校验失败：' + name);
    return file;
  }
  const tar = path.join(process.env.SystemRoot, 'System32', 'tar.exe');
  async function extract(name, digest, dir, label, start, end) {
    const file = path.join(payload, name);
    const size = (await fs.stat(file)).size;
    if (!size) throw Error('安装包文件为空：' + name);
    const mid = start + (end - start) * 0.30;
    function counter(stage, from, to) {
      let bytes = 0;
      status(stage, from);
      return (length) => {
        bytes += length;
        status(stage, from + (to - from) * Math.min(1, bytes / size));
      };
    }
    await verified(name, digest, counter(`正在校验${label}…`, start, mid));
    // Count bytes accepted by tar through the pipe. The last part of the
    // stage remains pending until tar has flushed the files and exited.
    const unpacked = counter(`正在解压${label}…`, mid, end - 1);
    const count = new Transform({ transform(chunk, _encoding, callback) {
      unpacked(chunk.length);
      callback(null, chunk);
    } });
    const process = run(tar, ['-xf', '-', '-C', dir], {windowsHide:true});
    try {
      await Promise.all([process, pipeline(createReadStream(file), count, process.child.stdin)]);
    } catch (error) {
      process.child.kill();
      // Prefer tar's error over a pipe broken because tar had already failed.
      await process;
      throw error;
    }
    status(`已解压${label}`, end);
  }
  const id = (...parts) => createHash('sha256').update(parts.join(':')).digest('hex');
  const runtime = await ready(path.join(dataRoot,'runtime'),id(m.runtime,m.requirements), async dir => {
    await extract('runtime.tar', m.runtime, dir, '离线运行环境', 4, 48);
    const python = path.join(dir,'python.exe'), uv = path.join(dir,'uv.exe');
    status('正在核对离线依赖…', 48);
    const req = await verified('installed.txt',m.requirements);
    await run(uv,['pip','sync','--offline','--no-index','--no-build','--no-config','--no-python-downloads','--python',python,req],{cwd:dir,windowsHide:true});
    await run(uv,['pip','check','--offline','--no-config','--python',python],{cwd:dir,windowsHide:true});
  });
  status('运行环境就绪', 53);
  const root = await ready(path.join(dataRoot,'versions'),id(m.game,m.desktop,m.runtime,m.requirements,m.launcher),async dir => {
    await extract('game.zip', m.game, dir, '游戏工程', 53, 79);
    const desktop=path.join(dir,'aes-desktop');
    await fs.mkdir(desktop);
    await extract('desktop.tar', m.desktop, desktop, '桌面界面', 79, 96);
    await fs.symlink(runtime,path.join(dir,'toolkit'),'junction');
    status('正在连接账号配置和日志目录…', 96);
    const defaults = path.join(dir,'config-defaults');
    await fs.rename(path.join(dir,'config'),defaults);
    for(const sub of ['config','log','screenshots']) {
      const shared = path.join(dataRoot,'user',sub);
      await fs.mkdir(shared,{recursive:true});
      await fs.symlink(shared,path.join(dir,sub),'junction');
    }
    for(const name of ['deploy.template.yaml','deploy.template-cn.yaml','template.json']) {
      const src=path.join(defaults,name), dst=path.join(dir,'config',name);
      // Only distribution templates belong to the installer. Live YAML and
      // every account database remain exclusively owned by the backend.
      const temp=dst+'.'+randomUUID()+'.partial';
      await fs.copyFile(src,temp); await fs.rename(temp,dst);
    }
    await fs.rename(path.join(dir,'gui.py'),path.join(dir,'portable_gui.py'));
    await fs.copyFile(await verified('installed_gui.py',m.launcher),path.join(dir,'gui.py'));
  });
  status('文件准备完成，正在打开桌面…', 100);
  return root;
}
module.exports={prepare,sha};
