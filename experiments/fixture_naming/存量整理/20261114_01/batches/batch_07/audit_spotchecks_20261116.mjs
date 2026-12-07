import fs from 'node:fs';
import path from 'node:path';
import crypto from 'node:crypto';
const root=path.resolve('experiments/fixture_naming/存量整理/20261114_01');
const sessions='C:/Users/rea1m/.codex/sessions/2026/11/16';
const sha=b=>crypto.createHash('sha256').update(b).digest('hex');
const get=p=>fs.readFileSync(path.join(root,p));
const freezePath='batches/batch_07/freeze_separate_20261116.json',planPath='batches/batch_07/spotcheck_plan_after_freeze_20261116.json';
const freezeBytes=get(freezePath),planBytes=get(planPath),freeze=JSON.parse(freezeBytes),plan=JSON.parse(planBytes);
if(sha(freezeBytes)!==plan.frozen_record.sha256||freeze.samples.length!==50||plan.assignment.length!==10)throw Error('freeze/plan mismatch');
const logNames={
 '0349':'rollout-2026-11-16T15-20-17-01a1e33a-64c9-7be1-ae39-33b174d17e72.jsonl',
 '0317':'rollout-2026-11-16T15-21-24-01a1e33b-682d-7aa0-812a-b5ae6a52c369.jsonl',
 '0350':'rollout-2026-11-16T15-22-17-01a1e33c-396d-7443-859c-0e6c123d9a08.jsonl',
 '0332':'rollout-2026-11-16T15-23-19-01a1e33d-2a6d-79b3-9607-d7d20c79fcc0.jsonl',
 '0313':'rollout-2026-11-16T15-24-19-01a1e33e-1776-7492-bd34-f10cad17efeb.jsonl',
 '0331':'rollout-2026-11-16T15-30-10-01a1e343-7143-73b1-a00f-35d59659e9e8.jsonl',
 '0327':'rollout-2026-11-16T15-31-11-01a1e344-5e8f-7190-9b08-72df43fb7bca.jsonl',
 '0347':'rollout-2026-11-16T15-33-37-01a1e346-97de-7f42-aded-a536cce4877d.jsonl',
 '0320':'rollout-2026-11-16T15-32-12-01a1e345-4eab-7f10-a31b-08e641e06e27.jsonl',
 '0309':'rollout-2026-11-16T15-34-44-01a1e347-9f65-75f3-a88b-35163c3c85d9.jsonl'};
const dirs=['reviews','spotchecks','spot_checks'];
function fmt(b){return !b.subarray(0,3).equals(Buffer.from([0xef,0xbb,0xbf]))&&!b.includes(13)&&b.at(-1)===10&&b.at(-2)!==10;}
const errs=[],checks=[];
for(const e of freeze.samples){if(sha(get(e.input_path))!==e.image_sha256||sha(get(e.proposal_path))!==e.proposal_sha256)errs.push(`${e.sample_id}: frozen files changed`);}
if(new Set(plan.assignment.map(x=>x.reviewer)).size!==10||new Set(plan.assignment.map(x=>x.sample_id)).size!==10)errs.push('assignment duplicate');
for(const a of plan.assignment){
 const id=a.sample_id.slice(-4), num=a.reviewer.slice(-4), entry=freeze.samples.find(x=>x.sample_id===a.sample_id);
 if(!entry || entry.author===a.reviewer || entry.revision_authors.includes(a.reviewer) || entry.all_recorded_reviewers.includes(a.reviewer))errs.push(`${id}: independence`);
 const names=dirs.flatMap(dir=>fs.existsSync(path.join(root,'batches/batch_07',dir))?fs.readdirSync(path.join(root,'batches/batch_07',dir)).filter(n=>n.startsWith(`${a.sample_id}_by_author_${num}_`)).map(n=>`batches/batch_07/${dir}/${n}`):[]);
 const obs=names.find(n=>n.includes('observation.json')), rev=names.find(n=>n.includes('review.json'));
 if(!obs||!rev){errs.push(`${id}: missing files`);continue;}
 const ob=get(obs),rb=get(rev),o=JSON.parse(ob),r=JSON.parse(rb);
 if(!fmt(ob)||!fmt(rb))errs.push(`${id}: text format`);
 if((o.reviewer??o.reviewer_agent??o.observer)!==a.reviewer||(r.reviewer??r.reviewer_agent)!==a.reviewer)errs.push(`${id}: identity`);
 if(o.sample_id!==a.sample_id||r.sample_id!==a.sample_id||o.image_sha256!==entry.image_sha256||r.image_sha256!==entry.image_sha256||r.observation_sha256!==sha(ob)||r.proposal_sha256!==entry.proposal_sha256||a.proposal_sha256!==entry.proposal_sha256||a.image_sha256!==entry.image_sha256)errs.push(`${id}: evidence binding`);
 const statedFreeze=r.freeze_sha256??r.frozen_manifest_sha256, statedPlan=r.plan_sha256??r.spotcheck_plan_sha256;
 if((statedFreeze&&statedFreeze!==sha(freezeBytes))||(statedPlan&&statedPlan!==sha(planBytes)))errs.push(`${id}: plan/freeze hash`);
 let verdict=r.verdict??r.result, followup=null;
 if(id==='0347'){
  const f=names.find(n=>n.endsWith('_followup.json'));if(!f){errs.push('0347: no followup');}else{const fb=get(f),j=JSON.parse(fb);followup={path:f,sha256:sha(fb),initial:verdict,result:j.result,crop_sha256:j.crop_sha256};if(!fmt(fb)||j.prior_review_sha256!==sha(rb)||j.observation_sha256!==sha(ob)||j.proposal_sha256!==entry.proposal_sha256||j.image_sha256!==entry.image_sha256||j.result!=='accepted'||sha(fs.readFileSync(j.crop_path))!==j.crop_sha256)errs.push('0347: followup mismatch');verdict=j.result;}
 }
 if(!['accept','accepted','pass','通过'].includes(verdict))errs.push(`${id}: unresolved verdict ${verdict}`);
 const raw=fs.readFileSync(path.join(sessions,logNames[id]),'utf8').split('\n').filter(Boolean).map(s=>JSON.parse(s));
 const calls=raw.filter(x=>x.type==='response_item'&&x.payload?.type==='custom_tool_call'&&x.timestamp>=plan.created_at_utc);
 const obsBase=path.basename(obs),reviewBase=path.basename(rev);
 const obsCall=calls.find(x=>x.payload.input?.includes(obsBase)&&/WriteAllText|writeFile|apply_patch|FileMode.*CreateNew/.test(x.payload.input));
 const reviewCall=calls.find(x=>x.payload.input?.includes(reviewBase)&&/WriteAllText|writeFile|apply_patch|FileMode.*CreateNew/.test(x.payload.input));
 const imageCall=calls.find(x=>obsCall&&x.ordinal<obsCall.ordinal&&x.payload.input?.includes(`${a.sample_id}.png`)&&/view_image|emitImage/.test(x.payload.input));
 const earlierProposalReads=calls.filter(x=>obsCall&&x.ordinal<obsCall.ordinal&&x.payload.input?.includes(a.sample_id)&&/proposal(?:_revision_01|_v2)?\.json/.test(x.payload.input));
 const order=!!imageCall&&!!obsCall&&!!reviewCall&&imageCall.ordinal<obsCall.ordinal&&obsCall.ordinal<reviewCall.ordinal&&!earlierProposalReads.length;
 if(!order)errs.push(`${id}: observation order not verified`);
 checks.push({sample_id:a.sample_id,reviewer:a.reviewer,author:entry.author,observation:{path:obs,sha256:sha(ob)},review:{path:rev,sha256:sha(rb),initial_result:r.verdict??r.result},followup,current_result:verdict,image_sha256:entry.image_sha256,proposal_sha256:entry.proposal_sha256,execution:{log:logNames[id],image_view_ordinal:imageCall?.ordinal??null,observation_write_ordinal:obsCall?.ordinal??null,review_write_ordinal:reviewCall?.ordinal??null,earlier_matching_proposal_calls:earlierProposalReads.map(x=>x.ordinal),order_verified:order}});
}
const out={audited_at_utc:new Date().toISOString(),auditor:'/root/batch07_freeze',freeze:{path:freezePath,sha256:sha(freezeBytes)},plan:{path:planPath,sha256:sha(planBytes)},checks,errors:errs,scope:'核验现存记录和执行日志，不重新判断图片内容；抽查不等于全量最终验收。',coverage:'50 位作者中随机抽取 10 张，仅覆盖 10 位作者；不能声称覆盖全部作者。',limitations:['执行顺序依据代理工具调用记录和文件哈希核对，不证明记录之外不存在其他读取。','0347 原记录为待核，后续同一抽查者放大原图更正观察并接受当前稿；首条记录保留。','序号统一、正式迁移、其他批次及最终验收仍未完成。']};
const dest=path.join(root,'batches/batch_07/spotcheck_independent_audit_20261116_v3.json');
fs.writeFileSync(dest,JSON.stringify(out,null,2)+'\n',{encoding:'utf8',flag:'wx'});
console.log(JSON.stringify({errors:errs,checks:checks.map(x=>({id:x.sample_id,execution:x.execution,current_result:x.current_result})),path:dest},null,2));
