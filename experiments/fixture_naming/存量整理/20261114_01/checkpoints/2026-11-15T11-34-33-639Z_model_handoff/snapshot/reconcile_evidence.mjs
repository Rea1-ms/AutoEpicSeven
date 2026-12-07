import fs from 'node:fs';
import path from 'node:path';
import crypto from 'node:crypto';
import { fileURLToPath } from 'node:url';

// Read evidence without changing author drafts or turning legacy approvals into acceptance.
const root = path.dirname(fileURLToPath(import.meta.url));
const stamp = new Date().toISOString().replace(/[:.]/g, '-');
const digest = bytes => crypto.createHash('sha256').update(bytes).digest('hex');
const hash = file => digest(fs.readFileSync(file));
const read = file => JSON.parse(fs.readFileSync(file, 'utf8').replace(/^\uFEFF/, ''));
const rel = file => path.relative(root, file).split(path.sep).join('/');
const lower = value => typeof value === 'string' ? value.toLowerCase() : '';
const files = folder => fs.existsSync(folder) ? fs.readdirSync(folder).sort() : [];
const write = (file, value) => {
  fs.mkdirSync(path.dirname(file), { recursive: true });
  fs.writeFileSync(file, JSON.stringify(value, null, 2) + '\n', { flag: 'wx' });
};
const snapshot = path.join(root, 'checkpoints', stamp);
const parseErrors = [];
function safeRead(file) {
  try { return read(file); }
  catch (error) { parseErrors.push({ path: rel(file), error: String(error) }); return null; }
}
function texts(file) {
  const bytes = fs.readFileSync(file);
  return { bom: bytes.subarray(0, 3).equals(Buffer.from([239, 187, 191])),
    cr: bytes.includes(13), final_lf: bytes.at(-1) === 10 };
}
function normalizeReview(file, samples) {
  const obj = safeRead(file);
  if (!obj || typeof obj.sample_id !== 'string' || !samples.has(obj.sample_id)) return null;
  const hashes = ['reviewed_proposal_sha256', 'reviewed_revision_sha256',
    'proposal_sha256', 'current_draft_sha256', 'revision_sha256']
    .map(key => obj[key]).filter(v => typeof v === 'string');
  const valid = [...new Set(hashes.map(lower).filter(v => /^[a-f0-9]{64}$/.test(v)))];
  const row = samples.get(obj.sample_id);
  const bound = valid.length === 1 ? row.versions.find(v => v.sha256 === valid[0]) : null;
  const obs = obj.independent_observations ?? obj.independent_observation ?? obj.observations;
  const observationFile = typeof obj.independent_observation_path === 'string'
    ? path.resolve(root, obj.independent_observation_path) : null;
  const hasObservation = !!obs || (observationFile?.startsWith(root + path.sep)
    && fs.existsSync(observationFile));
  const decision = lower(obj.decision);
  const normalized = ['accept', 'approve', 'pass'].includes(decision) ? 'accept'
    : ['request_revision', 'revise', 'reject'].includes(decision) ? 'request_revision' : 'unknown';
  const reviewer = obj.reviewer_agent ?? obj.reviewer ?? null;
  const uniqueReviewer = typeof reviewer === 'string' && reviewer.startsWith('/root/');
  const problems = [];
  if (!bound) problems.push('no_exact_version_binding');
  if (bound && bound.path !== row.current?.path) problems.push('not_current_version');
  if (!hasObservation) problems.push('independent_observation_missing');
  if (!uniqueReviewer) problems.push('reviewer_identity_unresolved');
  if (row.authors.includes(reviewer)) problems.push('reviewer_is_author_or_reviser');
  if (obj.source_sha256 && lower(obj.source_sha256) !== row.source_sha256) problems.push('source_hash_mismatch');
  if (Array.isArray(obj.issues) && obj.issues.length && normalized === 'accept') problems.push('accepted_with_open_issues');
  return { path: rel(file), file_sha256: hash(file), sample_id: obj.sample_id,
    reviewer_agent: reviewer, raw_decision: obj.decision, normalized_decision: normalized,
    reviewed_sha256: valid.length === 1 ? valid[0] : null,
    matched_version: bound?.path ?? null, problems,
    issues: obj.issues ?? [], eligible_current_accept: normalized === 'accept' && !problems.length,
    formatting: texts(file) };
}

const manifest = read(path.join(root, 'source_manifest.json'));
const samples = new Map();
const sourceErrors = [];
const batchRows = [];
for (const batchId of files(path.join(root, 'batches')).filter(v => /^batch_\d+$/.test(v))) {
  const folder = path.join(root, 'batches', batchId);
  const bm = read(path.join(folder, 'manifest.json'));
  for (const sample of bm.samples) {
    const sid = sample.sample_id;
    const worker = path.join(folder, 'workers', sid);
    const names = files(worker).filter(v => v === 'proposal.json' || /^revision_\d{2}\.json$/.test(v));
    const versions = names.map(name => {
      const file = path.join(worker, name);
      const data = safeRead(file);
      return { path: rel(file), sha256: hash(file), data, formatting: texts(file) };
    });
    const current = versions.at(-1) ?? null;
    const errors = [];
    if (current) {
      const data = current.data;
      if (!data || data.sample_id !== sid) errors.push('sample_id_invalid');
      if (!/^[a-z0-9]+(?:_[a-z0-9]+)+_\d{2}\.png$/.test(data?.proposed_name ?? '')) errors.push('filename_invalid');
      if (!Array.isArray(data?.visible_facts) || !Array.isArray(data?.uncertain)
        || typeof data?.description_zh !== 'string' || typeof data?.confidence !== 'number') errors.push('schema_invalid');
      if (data?.source_sha256 && lower(data.source_sha256) !== sample.sha256) errors.push('proposal_source_hash_mismatch');
      if (current.formatting.bom || current.formatting.cr || !current.formatting.final_lf) errors.push('current_text_format_invalid');
    }
    const input = path.join(root, 'inputs', sid + sample.extension);
    if (!fs.existsSync(input) || hash(input) !== sample.sha256) errors.push('input_bytes_mismatch');
    const authors = [...new Set(versions.flatMap(v => [v.data?.author_agent, v.data?.revision_author_agent,
      v.data?.reviser_agent]).filter(Boolean))];
    samples.set(sid, { sample_id: sid, batch_id: batchId, source_sha256: sample.sha256,
      versions, current, authors, authorship_complete: authors.length > 0,
      errors, reviews: [], spot_checks: [] });
  }
  batchRows.push({ batch_id: batchId, input_count: bm.samples.length });
}
for (const sample of manifest.unique_samples) {
  for (const alias of sample.source_aliases) {
    if (!fs.existsSync(alias) || hash(alias) !== sample.sha256) sourceErrors.push({ sample_id: sample.sample_id, path: alias });
  }
}
for (const batch of batchRows) {
  for (const dir of ['reviews', 'spot_checks']) {
    const folder = path.join(root, 'batches', batch.batch_id, dir);
    for (const name of files(folder).filter(v => v.endsWith('.json') && !v.includes('summary'))) {
      const row = normalizeReview(path.join(folder, name), samples);
      if (row) samples.get(row.sample_id)[dir].push(row);
    }
  }
}
for (const row of samples.values()) {
  row.current_peer_accept = row.reviews.some(v => v.eligible_current_accept);
  const currentReject = row.reviews.some(v => v.normalized_decision === 'request_revision'
    && v.matched_version === row.current?.path);
  row.state = !row.current ? 'unassigned' : row.errors.length ? 'mechanical_repair_needed'
    : currentReject ? 'review_issue_open' : !row.current_peer_accept ? 'current_peer_review_missing'
    : !row.authorship_complete ? 'authorship_reconciliation_needed' : 'pending_batch_acceptance';
}
for (const batch of batchRows) {
  const rows = [...samples.values()].filter(v => v.batch_id === batch.batch_id);
  batch.author_draft_count = rows.filter(v => v.current).length;
  batch.unassigned_count = rows.length - batch.author_draft_count;
  batch.current_peer_accept_count = rows.filter(v => v.current_peer_accept).length;
  batch.state_counts = Object.fromEntries([...new Set(rows.map(v => v.state))].map(s => [s, rows.filter(v => v.state === s).length]));
  batch.spot_check_record_count = rows.reduce((n, v) => n + v.spot_checks.length, 0);
  batch.acceptance_gate = 'not_yet_authorized_by_complete_batch_evidence';
}
const rows = [...samples.values()];
const currentVersions = rows.filter(v => v.current).map(v => ({ sample_id: v.sample_id,
  proposal: v.current.path, sha256: v.current.sha256 }));
const report = { updated_at_utc: new Date().toISOString(), source_errors: sourceErrors, parse_errors: parseErrors,
  counts: { unique_content_count: rows.length, source_path_count: manifest.unique_samples.reduce((n, v) => n + v.source_aliases.length, 0),
    author_drafts: currentVersions.length, unassigned: rows.length - currentVersions.length,
    current_peer_accept: rows.filter(v => v.current_peer_accept).length, fully_accepted: 0 },
  by_batch: batchRows, samples: rows.map(v => ({ ...v,
    current: v.current ? { ...v.current, data: undefined } : null,
    versions: v.versions.map(x => ({ ...x, data: undefined })) })) };
write(path.join(snapshot, 'evidence_report.json'), report);
const previous = path.join(root, 'continuation_status.json');
if (fs.existsSync(previous)) fs.copyFileSync(previous, path.join(snapshot, 'continuation_status_before.json'), fs.constants.COPYFILE_EXCL);
const status = { updated_at_utc: report.updated_at_utc, counts: report.counts,
  by_batch: batchRows, current_versions: currentVersions,
  missing_sample_ids: rows.filter(v => !v.current).map(v => v.sample_id),
  evidence_report: rel(path.join(snapshot, 'evidence_report.json')),
  final_acceptance_note: '逐图当前版本复核和批末抽查分开计数。抽查发现的问题、扩查、重新抽查及正式整合全部完成后才计为整批验收。' };
fs.writeFileSync(previous, JSON.stringify(status, null, 2) + '\n');
console.log(JSON.stringify({ counts: report.counts, by_batch: batchRows,
  source_errors: sourceErrors.length, parse_errors: parseErrors.length, report: rel(path.join(snapshot, 'evidence_report.json')) }, null, 2));
