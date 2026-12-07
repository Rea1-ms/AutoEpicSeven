import fs from 'node:fs';
import path from 'node:path';
import crypto from 'node:crypto';

const root = path.resolve('experiments/fixture_naming/存量整理/20261114_01');
const reportPath = 'checkpoints/2026-11-16T09-26-16-467Z/evidence_report.json';
const reportBytes = fs.readFileSync(path.join(root, reportPath));
const report = JSON.parse(reportBytes);
const hash = bytes => crypto.createHash('sha256').update(bytes).digest('hex');
const readHash = p => hash(fs.readFileSync(path.join(root, p)));
const samples = report.samples.filter(s => s.batch_id === 'batch_07');
if (samples.length !== 50 || report.source_errors.length || report.parse_errors.length) throw Error('incomplete source evidence');
const entries = samples.map(s => {
  if (!s.current_peer_accept || !s.authorship_complete || s.errors.length || !s.current) throw Error(`incomplete ${s.sample_id}`);
  const inputPath = `inputs/${s.sample_id}.png`;
  if (readHash(inputPath) !== s.source_sha256 || readHash(s.current.path) !== s.current.sha256) throw Error(`hash mismatch ${s.sample_id}`);
  const fmt = s.current.formatting;
  if (fmt.bom || fmt.cr || !fmt.exactly_one_final_lf) throw Error(`proposal format ${s.sample_id}`);
  const reviews = s.reviews.filter(r => r.eligible_current_accept && !r.formatting.bom && !r.formatting.cr && r.formatting.exactly_one_final_lf);
  if (!reviews.length) throw Error(`missing review ${s.sample_id}`);
  for (const r of reviews) if (readHash(r.path) !== r.file_sha256 || r.reviewed_sha256 !== s.current.sha256) throw Error(`review mismatch ${s.sample_id}`);
  const allReviewers = [...new Set(s.reviews.map(r => r.reviewer_agent).filter(Boolean))];
  return {sample_id:s.sample_id, input_path:inputPath, image_sha256:s.source_sha256, proposal_path:s.current.path, proposal_sha256:s.current.sha256, author:s.original_author, revision_authors:s.revision_authors, accepted_reviews:reviews.map(r => ({path:r.path, sha256:r.file_sha256, reviewer:r.reviewer_agent})), all_recorded_reviewers:allReviewers, revision_evidence:s.revision_evidence, historical_image_hash_issues:s.historical_image_hash_issues, posthoc_observation_audit:s.posthoc_observation_audit};
});
const seed = 'batch07-20261116-frozen-v1';
const ranking = entries.map(e => ({sample_id:e.sample_id, rank_sha256:hash(Buffer.from(`${seed}:${e.sample_id}`, 'utf8'))})).sort((a,b) => a.rank_sha256.localeCompare(b.rank_sha256) || a.sample_id.localeCompare(b.sample_id));
const selected = ranking.slice(0,10);
const candidates = Array.from({length:10},(_,i)=>`/root/author_${String(311+i).padStart(4,'0')}`);
const assignment = [];
function allocate(i, available) {
  if (i === selected.length) return true;
  const entry = entries.find(e => e.sample_id === selected[i].sample_id);
  for (const reviewer of available) {
    if (reviewer === entry.author || entry.revision_authors.includes(reviewer) || entry.all_recorded_reviewers.includes(reviewer)) continue;
    assignment.push({...selected[i], reviewer});
    if (allocate(i+1, available.filter(x => x !== reviewer))) return true;
    assignment.pop();
  }
  return false;
}
if (!allocate(0,candidates)) throw Error('no independent assignment');
const output = {created_at_utc:new Date().toISOString(), purpose:'冻结当前提案以供批末抽查，不代表批次通过或最终验收', report:{path:reportPath,sha256:hash(reportBytes)}, freeze:entries, sampling:{seed, method:'对种子、冒号、稳定样本编号组成的 UTF-8 字节计算 SHA-256，按十六进制升序取前十，不放回；同值按编号升序', ranking, candidate_reviewers:candidates, assignment, assignment_method:'按抽中顺序及候选人列表顺序回溯，排除该图作者、修订者及所有记录的复核者，每人最多一张', coverage_limitation:'本批为 50 位不同作者各写一张；抽 10 张只能覆盖 10 位作者，无法满足默认方案中每位作者各抽一张，不能宣称覆盖全部作者。'}, limitations:['0301、0302、0304、0305 原互审的观察文件未直接以哈希绑定；事后证据核查和新增独立互审记录均保留。','0317 首稿图片校验值多一位，已另存更正版本并由原复核者复核；旧稿及问题保留。','0334 原观察及互审记录含回车，规范副本及独立机械复验证据保留，原记录未改。','本清单只核验现存证据及脚本判断，并非人工逐图看图或最终验收；抽查后如发现内容错误，按交接要求扩查及重审。']};
const destination = path.join(root,'batches/batch_07/frozen_proposals_and_spotcheck_plan_20261116.json');
fs.writeFileSync(destination,JSON.stringify(output,null,2)+'\n',{encoding:'utf8',flag:'wx'});
console.log(JSON.stringify({destination,selected:assignment},null,2));
