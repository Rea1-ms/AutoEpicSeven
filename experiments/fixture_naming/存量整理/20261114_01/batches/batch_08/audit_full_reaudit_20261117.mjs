import fs from 'node:fs';
import path from 'node:path';
import crypto from 'node:crypto';
const root=path.resolve('experiments/fixture_naming/存量整理/20261114_01');
const batch=path.join(root,'batches/batch_08');
const rev=path.join(batch,'reviews');
const sha=p=>crypto.createHash('sha256').update(fs.readFileSync(p)).digest('hex');
const read=p=>JSON.parse(fs.readFileSync(p,'utf8').replace(/^\uFEFF/,''));
const all=fs.readdirSync(rev);
const entries=[];
for(let i=351;i<=400;i++){
 const n=String(i).padStart(4,'0'), pre=`fixture_${n}_full_reaudit`;
 const files=all.filter(x=>x.startsWith(pre)&&x.endsWith('.json'));
 const selected=n==='0354'?`${pre}_blind_review.json`:n==='0382'||n==='0386'?`${pre}_review_v2.json`:`${pre}_review.json`;
 const record=path.join(rev,selected); if(!fs.existsSync(record)){entries.push({n,missing:selected});continue;}
 const r=read(record), obsName=(r.observation_path||r.observation_file||`${pre}_observation.json`).split(/[\\/]/).pop(), obs=path.join(rev,obsName);
 const image=path.join(root,`inputs/fixture_${n}.png`), rawProposal=r.proposal_path||r.proposal_file||r.reviewed_proposal_path;
 const p=rawProposal&&[path.join(root,rawProposal),path.join(batch,rawProposal)].find(x=>fs.existsSync(x));
 let o=fs.existsSync(obs)?read(obs):{};
 const reviewer=r.reviewer||r.reviewer_agent, author=r.author||r.author_agent, peer=r.original_peer_reviewer||r.prior_peer_reviewer; const sameReviewer=reviewer&&(reviewer===author||reviewer===peer);
 const expectedProposal=r.proposal_sha256||r.reviewed_proposal_sha256||r.hashes?.proposal, expectedObservation=r.observation_sha256||r.hashes?.observation, expectedImage=r.image_sha256||r.hashes?.image;
 const wd=path.join(batch,`workers/fixture_${n}`), proposals=fs.readdirSync(wd).filter(x=>/^proposal(?:_revision_\d+)?\.json$/.test(x)).sort(), current=proposals.at(-1), currentPath=current&&path.join(wd,current), currentHash=currentPath&&sha(currentPath);
 const linkedCurrent=all.filter(x=>x.startsWith(`fixture_${n}`)&&x.includes('revision')&&x.endsWith('.json')).flatMap(x=>{try{let q=read(path.join(rev,x));return JSON.stringify(q).includes(currentHash||'IMPOSSIBLE')?[{file:x,sha256:sha(path.join(rev,x)),reviewer:q.reviewer||q.reviewer_agent||null,result:q.result||q.decision||q.verdict||null}]:[]}catch{return[]}});
 entries.push({fixture:n,review:selected,review_sha256:sha(record),reviewer,author,peer:peer||null,identity_conflict:!!sameReviewer,observation:obsName,observation_exists:fs.existsSync(obs),observation_hash_match:fs.existsSync(obs)&&sha(obs)===expectedObservation,image_hash_match:sha(image)===expectedImage,proposal:rawProposal||null,proposal_hash_match:p?sha(p)===expectedProposal:null,expected_proposal_hash:expectedProposal||null,current_proposal:current,current_sha256:currentHash,review_bound_to_current:expectedProposal===currentHash,current_revision_records:linkedCurrent,observation_mtime_le_review:fs.existsSync(obs)?fs.statSync(obs).mtimeMs<=fs.statSync(record).mtimeMs:null,claimed_pre_observation:r.observation_before_proposal??o.observation_before_proposal??null,result:r.result||r.decision||r.verdict||null,related_files:files});
}
const terms={name:/莱梦|莱萝|lai[_-]?meng|lai[_-]?luo|lairuo/i,dialogue:/保祐|保护.{0,10}老大/i,background:/天体|日食|eclipse/i,wave:/战斗波次|3\/3/i};
const candidates=[];
for(let b=1;b<=7;b++){
 const dir=path.join(root,`batches/batch_${String(b).padStart(2,'0')}/workers`);if(!fs.existsSync(dir))continue;
 for(const worker of fs.readdirSync(dir)){
  const wd=path.join(dir,worker);if(!fs.statSync(wd).isDirectory())continue;
  for(const f of fs.readdirSync(wd).filter(x=>/^proposal.*\.json$/i.test(x))){const p=path.join(wd,f), data=fs.readFileSync(p,'utf8'), matched=Object.entries(terms).filter(([,re])=>re.test(data)).map(([k])=>k);if(matched.length)candidates.push({fixture:worker,path:path.relative(root,p).replaceAll('\\','/'),sha256:sha(p),matched});}
 }
}
const report={created_at_utc:new Date().toISOString(),auditor:'/root/batch08_reaudit_evidence_audit',scope:'静态证据核查，不看图；时间只核对文件修改时间和记录声明，不能证明实际读稿时间或模型真实身份。',entries,limitations:['实际身份及先看图后读稿无法由文件哈希独立证明，需结合执行记录；不能将声明和时间顺序当作事实证明。','每张当前版本及修订链须逐项人工核对，原始重审记录可能绑定修订前稿；未在此脚本中自动判定关闭。','0354 首次重审提前看到名称，采用另存盲审记录；原记录保留。','0379 修订后真实来源待协调者查证，其他标注元数据有缺口；有条件通过不等于最终验收。','原抽查 0364 和 0365 未绑定计划校验值；第二轮 0375 失败，0368 未执行；后续版本变更须先完成重审及问题关闭后重新冻结并另抽一轮。','0358 第二轮读稿后更正观察，额外独立复核不能抹去原过程限制。','候选来自文本匹配，含历史版本和泛化词，仅供逐图调查，不证明内容错误，也不能保证未命中的同类画面不存在。']};
for(const [name,obj] of [['independent_full_reaudit_evidence_20261117_v3.json',report],['cross_batch_same_issue_candidates_20261117_v3.json',{created_at_utc:report.created_at_utc,terms:Object.fromEntries(Object.entries(terms).map(([k,v])=>[k,v.source])),scope:'第1至7批工作目录中的提案文件文本匹配，不看图；历史稿和现稿均列，需逐图判断',candidates}]]){const p=path.join(batch,name);fs.writeFileSync(p,JSON.stringify(obj,null,2)+'\n',{flag:'wx'});}
console.log(JSON.stringify({total:entries.length,missing:entries.filter(x=>x.missing),identity_conflicts:entries.filter(x=>x.identity_conflict).map(x=>x.fixture),bad_image:entries.filter(x=>!x.image_hash_match).map(x=>x.fixture),bad_observation:entries.filter(x=>!x.observation_hash_match).map(x=>x.fixture),bad_proposal:entries.filter(x=>x.proposal_hash_match!==true).map(x=>[x.fixture,x.proposal_hash_match]),candidate_count:candidates.length},null,2));
