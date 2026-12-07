import fs from 'node:fs';
import path from 'node:path';
import crypto from 'node:crypto';
const root = path.resolve('experiments/fixture_naming/存量整理/20261114_01');
const priorPath = 'batches/batch_07/frozen_proposals_and_spotcheck_plan_20261116.json';
const priorBytes = fs.readFileSync(path.join(root, priorPath));
const prior = JSON.parse(priorBytes);
const sha = b => crypto.createHash('sha256').update(b).digest('hex');
const check = (p, expected) => { if (sha(fs.readFileSync(path.join(root,p))) !== expected) throw Error(`hash mismatch: ${p}`); };
check(prior.report.path,prior.report.sha256);
if (prior.freeze.length !== 50) throw Error('wrong sample count');
for (const e of prior.freeze) {
  check(e.input_path,e.image_sha256);
  check(e.proposal_path,e.proposal_sha256);
  for (const r of e.accepted_reviews) check(r.path,r.sha256);
  for (const r of e.revision_evidence) if (r.evidence_path && r.evidence_sha256) check(r.evidence_path,r.evidence_sha256);
}
const out = {frozen_at_utc:new Date().toISOString(),purpose:'单独冻结本批当前提案以供抽查；不是最终验收',prior_plan:{path:priorPath,sha256:sha(priorBytes),limitation:'先前计划在同一执行中计算冻结和抽样并同时保存，不作为本次按顺序抽样的依据；保留为历史记录'},evidence_report:prior.report,samples:prior.freeze,limitations:prior.limitations};
const dest=path.join(root,'batches/batch_07/freeze_separate_20261116.json');
fs.writeFileSync(dest,JSON.stringify(out,null,2)+'\n',{encoding:'utf8',flag:'wx'});
const bytes=fs.readFileSync(dest);
if (JSON.parse(bytes).samples.length !== 50) throw Error('readback failed');
console.log(JSON.stringify({path:dest,sha256:sha(bytes),frozen_at_utc:out.frozen_at_utc,samples:out.samples.length},null,2));
