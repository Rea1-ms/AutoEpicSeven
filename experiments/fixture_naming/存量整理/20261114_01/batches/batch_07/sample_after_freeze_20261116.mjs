import fs from 'node:fs';
import path from 'node:path';
import crypto from 'node:crypto';
const root=path.resolve('experiments/fixture_naming/存量整理/20261114_01');
const frozenPath='batches/batch_07/freeze_separate_20261116.json';
const frozenBytes=fs.readFileSync(path.join(root,frozenPath));
const freeze=JSON.parse(frozenBytes);
const sha=b=>crypto.createHash('sha256').update(b).digest('hex');
const expected='9592443a7cb21d4414f1cd22c9f03980e3ba44a9c8ac4866bbffe1b408a3f39d';
if (sha(frozenBytes)!==expected || freeze.samples.length!==50) throw Error('freeze hash or count mismatch');
for (const e of freeze.samples) {
  if (sha(fs.readFileSync(path.join(root,e.proposal_path)))!==e.proposal_sha256 || sha(fs.readFileSync(path.join(root,e.input_path)))!==e.image_sha256) throw Error(`changed since freeze: ${e.sample_id}`);
}
const seed='batch07-20261116-after-freeze-v2';
const rank=freeze.samples.map(e=>({sample_id:e.sample_id,rank_sha256:sha(Buffer.from(`${seed}:${e.sample_id}`,'utf8'))})).sort((a,b)=>a.rank_sha256<b.rank_sha256?-1:a.rank_sha256>b.rank_sha256?1:a.sample_id.localeCompare(b.sample_id));
const selected=rank.slice(0,10);
const candidates=Array.from({length:10},(_,i)=>`/root/author_${String(311+i).padStart(4,'0')}`);
const assignment=[];
function allocate(i,available){
 if(i===selected.length)return true;
 const entry=freeze.samples.find(e=>e.sample_id===selected[i].sample_id);
 for(const reviewer of available){
  if(reviewer===entry.author || entry.revision_authors.includes(reviewer) || entry.all_recorded_reviewers.includes(reviewer))continue;
  assignment.push({...selected[i],reviewer,proposal_sha256:entry.proposal_sha256,image_sha256:entry.image_sha256});
  if(allocate(i+1,available.filter(x=>x!==reviewer)))return true;
  assignment.pop();
 }
 return false;
}
if(!allocate(0,candidates))throw Error('no independent assignment');
const now=new Date();
if(now<=new Date(freeze.frozen_at_utc))throw Error('sampling must follow freeze');
const output={created_at_utc:now.toISOString(),frozen_record:{path:frozenPath,sha256:expected,frozen_at_utc:freeze.frozen_at_utc},seed,method:'对种子、冒号、稳定样本编号组成的 UTF-8 字节计算 SHA-256，按十六进制字典序排序，取前十，不放回；同值按编号排序。',ranking:rank,candidate_reviewers:candidates,assignment,assignment_method:'按抽中次序和候选人列表顺序回溯，排除该图作者、修订者和所有记录的互审者，十人各审一张。',coverage_limitation:'本批有 50 位作者各写一张；只抽 10 张只能覆盖 10 位作者，不能满足默认方案的每位作者各抽一张，不声称覆盖全部作者。',prior_plan_limitation:'历史计划在同次执行中计算冻结和抽样并一起保存，不采用其样本；本计划在单独冻结文件写入并读回校验后，以新固定种子另行生成。',scope:'仅是待执行的抽查计划，并非抽查结果或最终验收。'};
const dest=path.join(root,'batches/batch_07/spotcheck_plan_after_freeze_20261116.json');
fs.writeFileSync(dest,JSON.stringify(output,null,2)+'\n',{encoding:'utf8',flag:'wx'});
const bytes=fs.readFileSync(dest);
if(JSON.parse(bytes).assignment.length!==10)throw Error('plan readback failed');
console.log(JSON.stringify({path:dest,sha256:sha(bytes),created_at_utc:output.created_at_utc,assignment},null,2));
