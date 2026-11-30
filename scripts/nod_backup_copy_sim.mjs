// CI-only reproduction of Runtipi 4.12.0's metadata-losing archive stages.
// No production paths, no real secrets. Never use as a backup utility.
import fs from 'node:fs/promises';
import { constants } from 'node:fs';
import path from 'node:path';
import { execFileSync } from 'node:child_process';
import assert from 'node:assert/strict';

assert.equal(process.env.GITHUB_ACTIONS,'true');
assert.equal(process.env.RUNNER_ENVIRONMENT,'github-hosted');
assert.equal(process.getuid(),0);
const [mode,...args] = process.argv.slice(2);
assert.equal(args.length,4);
const base=path.dirname(args[0]);
assert.match(base,/^\/tmp\/nod-ci-[A-Za-z0-9_-]+$/);
for(const value of args) assert.equal(path.dirname(value),base);

async function copy(src,dst) {
  let h;
  try {
    h=await fs.open(src,constants.O_RDONLY|constants.O_NOFOLLOW|constants.O_NONBLOCK);
  } catch(e) {
    if(e.code!=='ELOOP') throw e;
    await fs.symlink(await fs.readlink(src),dst);
    return;
  }
  try {
    const s=await h.stat();
    const fd='/proc/self/fd/'+h.fd;
    if(s.isDirectory()) {
      await fs.mkdir(dst,{recursive:true});
      for(const name of await fs.readdir(fd))
        await copy(path.join(fd,name),path.join(dst,name));
    } else if(s.isFile() && s.nlink===1) {
      await fs.copyFile(fd,dst);
    } else throw Error('Unsupported backup entry');
  } finally { await h.close(); }
}
const opts={recursive:true,dereference:false,verbatimSymlinks:true};
if(mode==='backup') {
  const [app,config,archive,stage]=args;
  await fs.mkdir(stage,{mode:0o700});
  const q=path.join(stage,'quarantine');
  const content=path.join(stage,'content');
  await fs.mkdir(q);await fs.mkdir(content);
  for(const [src,name] of [[app,'app-data'],[config,'user-config']]) {
    const dst=path.join(q,name);
    await copy(src,dst);
    await fs.cp(dst,path.join(content,name),opts);
  }
  execFileSync('tar',['-zcpf',archive,'-C',content,'.']);
  await fs.chmod(archive,0o600);
} else if(mode==='restore') {
  const [archive,app,config,stage]=args;
  await fs.mkdir(stage,{mode:0o700});
  // Archive is created by this same disposable test; no user-supplied input.
  execFileSync('tar',['-xzpf',archive,'-C',stage]);
  await fs.cp(path.join(stage,'app-data'),app,opts);
  await fs.cp(path.join(stage,'user-config'),config,opts);
} else throw Error('Invalid simulation mode');
