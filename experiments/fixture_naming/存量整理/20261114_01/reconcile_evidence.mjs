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
const imageKeys = ['source_sha256', 'source_image_sha256', 'image_sha256', 'image_copy_sha256'];
const sampleMatches = (obj, expected) => {
  const values = ['sample_id', 'fixture_id', 'fixture'].filter(k => obj?.[k] !== undefined).map(k => obj[k]);
  return values.length > 0 && values.every(v => v === expected);
};
const imageMatches = (obj, expected, required = false) => {
  const vals = imageKeys.filter(k => obj?.[k] !== undefined).map(k => lower(obj[k]));
  return (!required || vals.length > 0) && vals.every(v => /^[a-f0-9]{64}$/.test(v) && v === expected);
};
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
    cr: bytes.includes(13), final_lf: bytes.at(-1) === 10,
    exactly_one_final_lf: bytes.at(-1) === 10 && bytes.at(-2) !== 10 };
}
// Follow only same-sample, same-reviewer records bound to known versions and the
// same input. A prior review reference is not itself proof of independent observation.
function hasIndependentObservation(obj, row, reviewer, visited = new Set()) {
  const obs = obj.independent_observations ?? obj.independent_observation ?? obj.observations;
  if (row.batch_id !== 'batch_07' && typeof obs === 'string' && obs.trim() && !/\.json$/i.test(obs.trim())) return true;
  if (row.batch_id !== 'batch_07' && obs && typeof obs === 'object' && !Array.isArray(obs)
      && (!(obs.sample_id ?? obs.id) || (obs.sample_id ?? obs.id) === row.sample_id)) return true;
  for (const key of ['independent_observation_path', 'independent_observations_path', 'observation_path', 'observation_file', 'independent_observation']) {
    const expectedHash = obj.independent_observation_sha256 ?? obj.independent_observations_sha256 ?? obj.observation_sha256;
    if (!/^[a-f0-9]{64}$/.test(lower(expectedHash))) continue;
    const directory = path.join(root, 'batches', row.batch_id, 'reviews');
    const candidates = files(directory).filter(n => n.endsWith('.json')).map(n => path.join(directory, n));
    let matches = candidates.filter(f => hash(f) === lower(expectedHash));
    if (typeof obj[key] === 'string') {
      const named = obj[key].replace(/\\/g, '/');
      const possible = [path.resolve(root, named), path.resolve(directory, named)];
      matches = matches.filter(f => possible.includes(path.resolve(f)));
    }
    if (matches.length !== 1) continue;
    const file = matches[0];
    if (typeof obj[key] === 'string' && path.basename(obj[key].replace(/\\/g, '/')) !== path.basename(file)) continue;
    if (path.extname(file).toLowerCase() !== '.json') continue;
    const observationHash = expectedHash;
    const data = safeRead(file);
    if ((data?.reviewer_agent ?? data?.reviewer ?? data?.observer_agent ?? data?.observer) !== reviewer) continue;
    if (sampleMatches(data, row.sample_id) && imageMatches(data, row.source_sha256, true)
      && ((Array.isArray(data.visible_facts ?? data.observations) && (data.visible_facts ?? data.observations).length)
        || (typeof data.observation_zh === 'string' && data.observation_zh.trim())
        || (Array.isArray(data.observation_zh) && data.observation_zh.some(v => typeof v === 'string' && v.trim()))
        || (Array.isArray(data.visible_state) && data.visible_state.some(v => typeof v === 'string' && v.trim()))
        || (typeof data.observation === 'string' && data.observation.trim())
        || (data.observation && typeof data.observation === 'object' && !Array.isArray(data.observation)
          && Object.values(data.observation).some(v => typeof v === 'string' && v.trim()))
        || (typeof data.page === 'string' && typeof data.visible_state === 'string')
        || (data.independent_observation && typeof data.independent_observation === 'object' && Object.keys(data.independent_observation).length)
        || (Array.isArray(data.observation) && data.observation.some(v => typeof v === 'string' && v.trim()))
        || (Array.isArray(data.observed_state) && data.observed_state.some(v => typeof v === 'string' && v.trim()))
        || (Array.isArray(data.visible_states) && data.visible_states.some(v => typeof v === 'string' && v.trim())))) return true;
    if (data?.sample_id === row.sample_id && imageMatches(data, row.source_sha256, true)
      && (data.independent_observation || (data.page && data.object && data.visible_state))) return true;
    // Single-image observation records with alternate field names are accepted
    // only with an explicit matching file hash, image hash and reviewer identity.
    const content = data?.observation ?? data?.observations ?? data?.independent_observation;
    const nonempty = typeof content === 'string' ? !!content.trim()
      : Array.isArray(content) ? content.some(v => typeof v === 'string' && v.trim())
      : content && typeof content === 'object' && Object.values(content).some(v => typeof v === 'string' && v.trim());
    if (observationHash && /^[a-f0-9]{64}$/.test(lower(observationHash))
      && data?.sample_id === row.sample_id && imageMatches(data, row.source_sha256, true)
      && nonempty) return true;
    if (!Array.isArray(data?.observations)) continue;
    if (data.observations.some(v => (v.sample_id ?? v.id) === row.sample_id
      && lower(v.image_sha256 ?? v.source_sha256) === row.source_sha256)) return true;
  }
  for (const key of ['previous_review', 'previous_review_path', 'prior_review_path', 'prior_review_sha256']) {
    const priorHash = obj.previous_review_sha256 ?? obj.prior_review_sha256;
    if (!/^[a-f0-9]{64}$/.test(lower(priorHash))) continue;
    const folder = path.join(root, 'batches', row.batch_id, 'reviews');
    const found = files(folder).filter(n => n.endsWith('.json')).map(n => path.join(folder, n)).filter(f => hash(f) === lower(priorHash));
    if (found.length !== 1) continue;
    const file = found[0];
    if (visited.has(file)) continue;
    if (typeof obj[key] === 'string' && key !== 'prior_review_sha256'
      && path.basename(obj[key].replace(/\\/g, '/')) !== path.basename(file)) continue;
    visited.add(file);
    const prior = safeRead(file);
    if (!prior || prior.sample_id !== row.sample_id || (prior.reviewer_agent ?? prior.reviewer) !== reviewer
      || !imageMatches(prior, row.source_sha256, true)) continue;
    const hashes = ['reviewed_proposal_sha256', 'reviewed_revision_sha256', 'proposal_sha256',
      'current_draft_sha256', 'revision_sha256', 'revision_proposal_sha256'].map(k => lower(prior[k])).filter(Boolean);
    if (new Set(hashes).size !== 1 || !row.versions.some(v => v.sha256 === hashes[0])) continue;
    if (hasIndependentObservation(prior, row, reviewer, visited)) return true;
  }
  return false;
}
function normalizeReview(file, samples) {
  const obj = safeRead(file);
  const sampleId = obj?.sample_id ?? obj?.fixture_id ?? obj?.fixture;
  if (!obj || typeof sampleId !== 'string' || !samples.has(sampleId) || !sampleMatches(obj, sampleId)) return null;
  const hashes = ['reviewed_proposal_sha256', 'reviewed_revision_sha256',
    'proposal_sha256', 'current_draft_sha256', 'revision_sha256', 'revision_proposal_sha256']
    .map(key => obj[key]).filter(v => typeof v === 'string');
  const valid = [...new Set(hashes.map(lower).filter(v => /^[a-f0-9]{64}$/.test(v)))];
  const row = samples.get(sampleId);
  const bound = valid.length === 1 ? row.versions.find(v => v.sha256 === valid[0]) : null;
  const reviewer = obj.reviewer_agent ?? obj.reviewer ?? null;
  const hasObservation = hasIndependentObservation(obj, row, reviewer);
  const decision = lower(obj.decision ?? obj.result ?? obj.verdict ?? obj.conclusion);
  const normalized = ['accept', 'approve', 'approved', 'accepted', 'pass', 'accept_content', '通过', '内容可接受'].includes(decision) || decision.startsWith('通过：') ? 'accept'
    : ['request_revision', 'revision_required', 'revise', 'reject'].includes(decision) ? 'request_revision' : 'unknown';
  const uniqueReviewer = typeof reviewer === 'string' && reviewer.startsWith('/root/');
  const problems = [];
  if (!bound) problems.push('no_exact_version_binding');
  if (bound && bound.path !== row.current?.path) problems.push('not_current_version');
  if (!hasObservation) problems.push('independent_observation_missing');
  const priorPath = obj.previous_review_path ?? obj.prior_review_path ?? obj.previous_review;
  const priorHash = obj.previous_review_sha256 ?? obj.prior_review_sha256;
  if (priorHash) {
    const folder = path.join(root, 'batches', row.batch_id, 'reviews');
    const matching = files(folder).filter(n => n.endsWith('.json')).map(n => path.join(folder, n))
      .filter(f => hash(f) === lower(priorHash));
    if (matching.length !== 1 || (typeof priorPath === 'string'
      && path.basename(priorPath.replace(/\\/g, '/')) !== path.basename(matching[0]))) problems.push('prior_review_hash_mismatch');
  }
  if (!uniqueReviewer) problems.push('reviewer_identity_unresolved');
  if (row.authors.includes(reviewer)) problems.push('reviewer_is_author_or_reviser');
  if (!row.authorship_complete) problems.push('author_or_reviser_identity_incomplete');
  if (!imageMatches(obj, row.source_sha256, ['batch_07', 'batch_08'].includes(row.batch_id))) problems.push('source_hash_mismatch');
  if (Array.isArray(obj.issues) && obj.issues.length && normalized === 'accept') problems.push('accepted_with_open_issues');
  return { path: rel(file), file_sha256: hash(file), sample_id: sampleId,
    reviewer_agent: reviewer, raw_decision: obj.decision, normalized_decision: normalized,
    reviewed_sha256: valid.length === 1 ? valid[0] : null,
    matched_version: bound?.path ?? null, problems,
    issues: obj.issues ?? [], eligible_current_accept: normalized === 'accept' && !problems.length,
    formatting: texts(file) };
}

const manifest = read(path.join(root, 'source_manifest.json'));
const formatEvidencePath = path.join(root, 'batch02_format_revision_evidence_20261115.json');
const formatReviewPath = path.join(root, 'batch02_format_mechanical_review_root_format_review_20261115.json');
const formatEvidence = fs.existsSync(formatEvidencePath) ? read(formatEvidencePath) : null;
const formatReview = fs.existsSync(formatReviewPath) ? read(formatReviewPath) : null;
function mechanicalRecord(sid, versions) {
  if (!formatEvidence || !formatReview || formatReview.source_evidence_path !== rel(formatEvidencePath)
    || lower(formatReview.source_evidence_sha256) !== hash(formatEvidencePath)) return null;
  const a = formatEvidence.records.filter(v => v.sample_id === sid);
  const b = formatReview.records.filter(v => v.sample_id === sid);
  if (a.length !== 1 || b.length !== 1) return null;
  const [record] = a, [review] = b;
  const old = versions.find(v => v.path === record.previous_path && v.sha256 === lower(record.previous_sha256));
  const next = versions.find(v => v.path === record.new_path && v.sha256 === lower(record.new_sha256));
  const operator = record.operator_agent;
  const checker = formatReview.reviewer_agent;
  if (!old || !next || !operator?.startsWith('/root/') || operator !== formatEvidence.operator_agent
    || !checker?.startsWith('/root/') || checker === operator
    || review.previous_path !== old.path || lower(review.previous_sha256) !== old.sha256
    || review.new_path !== next.path || lower(review.new_sha256) !== next.sha256) return null;
  const previous = fs.readFileSync(path.join(root, old.path), 'utf8');
  const normalized = previous.replace(/\r\n?/g, '\n').replace(/\n+$/, '') + '\n';
  const nextBytes = fs.readFileSync(path.join(root, next.path));
  if (!Buffer.from(normalized, 'utf8').equals(nextBytes) || next.formatting.bom
    || next.formatting.cr || !next.formatting.exactly_one_final_lf) return null;
  if (JSON.stringify(old.data) !== JSON.stringify(next.data)) return null;
  return { previous_path: old.path, previous_sha256: old.sha256, new_path: next.path,
    new_sha256: next.sha256, operator_agent: operator, reviewer_agent: checker,
    prior_review_records: review.prior_review_records ?? [],
    evidence_path: rel(formatEvidencePath), evidence_sha256: hash(formatEvidencePath),
    mechanical_review_path: rel(formatReviewPath), mechanical_review_sha256: hash(formatReviewPath) };
}
const samples = new Map();
const sourceErrors = [];
const batchRows = [];
for (const batchId of files(path.join(root, 'batches')).filter(v => /^batch_\d+$/.test(v))) {
  const folder = path.join(root, 'batches', batchId);
  const bm = read(path.join(folder, 'manifest.json'));
  for (const sample of bm.samples) {
    const sid = sample.sample_id;
    const worker = path.join(folder, 'workers', sid);
    const names = files(worker).filter(v => v === 'proposal.json' || /^revision_\d{2}\.json$/.test(v)
      || /^proposal_revision_\d{2}\.json$/.test(v) || /^proposal_v\d+\.json$/.test(v));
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
      const confidence = data?.confidence;
      const validConfidenceLabel = v => typeof v === 'string' && /^(high|medium|low|高|中|低|未知)(?:[：:].+)?$/i.test(v.trim());
      const confidenceValid = (typeof confidence === 'number' && Number.isFinite(confidence))
        || validConfidenceLabel(confidence)
        || (confidence && typeof confidence === 'object' && !Array.isArray(confidence)
          && Object.keys(confidence).length > 0 && Object.values(confidence).every(validConfidenceLabel));
      if (!Array.isArray(data?.visible_facts) || !Array.isArray(data?.uncertain)
        || typeof data?.description_zh !== 'string' || !confidenceValid) errors.push('schema_invalid');
      if (!imageMatches(data, sample.sha256, ['batch_07', 'batch_08'].includes(batchId))) errors.push('proposal_source_hash_mismatch');
      if (current.formatting.bom || current.formatting.cr || !current.formatting.exactly_one_final_lf) errors.push('current_text_format_invalid');
    }
    const input = path.join(root, 'inputs', sid + sample.extension);
    if (!fs.existsSync(input) || hash(input) !== sample.sha256) errors.push('input_bytes_mismatch');
    const original = versions.find(v => v.path.endsWith('/proposal.json'));
    const originalAuthor = original?.data?.author_agent ?? original?.data?.author ?? null;
    const imageHashIssues = versions.filter(v => !imageMatches(v.data, sample.sha256, ['batch_07', 'batch_08'].includes(batchId)))
      .map(v => ({ path: v.path, sha256: v.sha256, error: 'proposal_source_hash_mismatch' }));
    const externalRevisions = new Map();
    for (const v of versions.filter(x => /\/proposal_(?:revision_\d{2}|v\d+)\.json$/.test(x.path))) {
      const candidates = files(worker).filter(n => /^revision_(?:\d{2}_(?:record|evidence)|v\d+_evidence)\.json$/.test(n));
      const evidence = candidates.map(n => ({ file: path.join(worker, n), data: safeRead(path.join(worker, n)) }))
        .filter(e => e.data?.sample_id === sid && imageMatches(e.data, sample.sha256, true)
          && [e.data.original_sha256, e.data.original_proposal_sha256, e.data.previous_proposal_sha256,
            e.data.previous_sha256, e.data.old_proposal_sha256, e.data.before_sha256].filter(h => h !== undefined).length > 0
          && [e.data.original_sha256, e.data.original_proposal_sha256, e.data.previous_proposal_sha256,
            e.data.previous_sha256, e.data.old_proposal_sha256, e.data.before_sha256].filter(h => h !== undefined).every(h => lower(h) === original?.sha256)
          && [e.data.revision_sha256, e.data.revised_sha256, e.data.revised_proposal_sha256,
            e.data.new_proposal_sha256, e.data.revision_proposal_sha256, e.data.after_sha256].filter(h => h !== undefined).length > 0
          && [e.data.revision_sha256, e.data.revised_sha256, e.data.revised_proposal_sha256,
            e.data.new_proposal_sha256, e.data.revision_proposal_sha256, e.data.after_sha256].filter(h => h !== undefined).every(h => lower(h) === v.sha256));
      if (evidence.length !== 1) { errors.push('revision_evidence_missing_or_ambiguous'); continue; }
      const e = evidence[0], actor = e.data.revision_author ?? e.data.reviser ?? e.data.author_agent ?? e.data.revision_agent ?? e.data.operator;
      if (actor !== originalAuthor || !actor?.startsWith('/root/')) errors.push('revision_actor_unresolved');
      const evidenceReviewHash = e.data.review_sha256 ?? e.data.prior_review_sha256 ?? e.data.original_review_sha256;
      if (evidenceReviewHash) {
        const folder = path.join(root, 'batches', batchId, 'reviews');
        const matched = files(folder).filter(n => n.endsWith('.json')).map(n => path.join(folder, n))
          .filter(f => hash(f) === lower(evidenceReviewHash));
        if (matched.length !== 1 || !sampleMatches(safeRead(matched[0]), sid)) errors.push('revision_review_evidence_invalid');
      }
      externalRevisions.set(v.path, { revision_path: v.path, actor: actor === originalAuthor && actor?.startsWith('/root/') ? actor : null, original_sha256: original?.sha256,
        prior_review_sha256: evidenceReviewHash ?? null, evidence_path: rel(e.file), evidence_sha256: hash(e.file) });
    }
    const mechanical = mechanicalRecord(sid, versions);
    const revisers = versions.filter(v => !v.path.endsWith('/proposal.json')).map(v =>
      v.path === mechanical?.new_path ? mechanical.operator_agent :
        externalRevisions.get(v.path)?.actor ?? v.data?.revision_author_agent ?? v.data?.reviser_agent ?? v.data?.revision_agent ?? null);
    const authors = [...new Set([originalAuthor, ...revisers].filter(Boolean))];
    samples.set(sid, { sample_id: sid, batch_id: batchId, source_sha256: sample.sha256,
      versions, current, authors, original_author: originalAuthor, revision_authors: revisers, mechanical_revision: mechanical,
      revision_evidence: [...externalRevisions.values()], historical_image_hash_issues: imageHashIssues,
      authorship_complete: !!originalAuthor && revisers.every(Boolean),
      historical_authorship_candidate: batchId === 'batch_02' && /^fixture_005[1-9]$|^fixture_0060$/.test(sid)
        ? { path: 'batch02_0051_0060_authorship_execution_evidence_20261115.json',
          accepted_for_identity: false,
          reason: '执行记录未逐一证明现存历史文件字节与当时写出字节一致' } : null,
      workflow_deviation: batchId === 'batch_02' && /^fixture_005[1-5]$/.test(sid)
        ? '第一版修订由旧协调代理执行；与作者按意见修订的约定存在偏差，待处理' : null,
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
// This later audit identifies present-day bytes only; it cannot establish the
// observation's historical hash and must never grant a peer acceptance.
const earlyAuditFile = path.join(root, 'batches', 'batch_07', 'early_peer_evidence_audit_20261116.json');
if (fs.existsSync(earlyAuditFile)) {
  const audit = safeRead(earlyAuditFile);
  for (const record of audit?.sample_checks ?? []) {
    const row = samples.get(record.sample);
    if (!row || row.batch_id !== 'batch_07' || record.image_sha256 !== row.source_sha256) continue;
    const directory = path.join(root, 'batches', row.batch_id, 'reviews');
    const observation = path.join(directory, path.basename(record.observation_path));
    const first = path.join(directory, path.basename(record.first_review_path));
    const current = path.join(directory, path.basename(record.current_review_path));
    if (![observation, first, current].every(fs.existsSync)
      || hash(observation) !== lower(record.observation_sha256)
      || hash(first) !== lower(record.first_review_sha256)
      || hash(current) !== lower(record.current_review_sha256)
      || row.current?.sha256 !== lower(record.current_proposal_sha256)) continue;
    const obs = safeRead(observation), firstObj = safeRead(first), currentObj = safeRead(current);
    if (obs?.sample_id !== row.sample_id || firstObj?.sample_id !== row.sample_id || currentObj?.sample_id !== row.sample_id
      || (obs.reviewer_agent ?? obs.reviewer ?? obs.observer_agent ?? obs.observer) !== record.reviewer
      || (firstObj.reviewer_agent ?? firstObj.reviewer) !== record.reviewer
      || (currentObj.reviewer_agent ?? currentObj.reviewer) !== record.reviewer
      || !imageMatches(obs, row.source_sha256, true) || !imageMatches(currentObj, row.source_sha256, true)) continue;
    row.posthoc_observation_audit = { path: rel(earlyAuditFile), sha256: hash(earlyAuditFile),
      observation_sha256: record.observation_sha256, current_review_sha256: record.current_review_sha256,
      limitation: '事后核对现存文件，不证明观察文件历史哈希，也不自动计入互审通过。' };
  }
}
for (const row of samples.values()) {
  const revisionEvidence = row.revision_evidence.find(v => v.revision_path === row.current?.path);
  if (revisionEvidence?.prior_review_sha256) {
    const prior = row.reviews.find(v => v.file_sha256 === lower(revisionEvidence.prior_review_sha256));
    for (const review of row.reviews.filter(v => v.matched_version === row.current.path && v.eligible_current_accept)) {
      const closure = row.reviews.filter(v => v.matched_version === row.current.path && v.reviewer_agent === prior?.reviewer_agent)
        .some(v => { const raw = safeRead(path.join(root, v.path));
          if (row.batch_id !== 'batch_08') return v.normalized_decision === 'accept'
            && (raw?.issue_closed === true || raw?.issue_status === 'closed');
          return v.normalized_decision === 'accept' && v.problems.length === 0
            && lower(raw?.prior_review_sha256 ?? raw?.original_review_sha256) === prior?.file_sha256
            && (raw?.issue_closed === true || raw?.issue_status === 'closed'
              || (Array.isArray(raw?.issues_closed) && raw.issues_closed.length > 0)); });
      // A separate closure can bind a previously accepted revalidation. It is not
      // itself evidence of an independent observation or a new content review.
      const separateClosure = row.batch_id === 'batch_08' && row.reviews.some(v => {
        const raw = safeRead(path.join(root, v.path));
        if (!raw || raw.issue_status !== 'closed' || lower(raw.verdict) !== 'accept'
          || v.reviewer_agent !== prior?.reviewer_agent || !sampleMatches(raw, row.sample_id)
          || !imageMatches(raw, row.source_sha256, true)
          || lower(raw.original_review_sha256) !== prior.file_sha256
          || lower(raw.original_proposal_sha256) !== revisionEvidence.original_sha256
          || lower(raw.proposal_sha256) !== row.current.sha256) return false;
        const revalidation = row.reviews.find(r => r.file_sha256 === lower(raw.revalidation_sha256));
        if (!revalidation || revalidation.reviewer_agent !== prior.reviewer_agent
          || revalidation.matched_version !== row.current.path || !revalidation.eligible_current_accept) return false;
        const revalidationRaw = safeRead(path.join(root, revalidation.path));
        const oldVersion = row.versions.find(version => version.sha256 === revisionEvidence.original_sha256);
        if (!oldVersion || lower(revalidationRaw?.revision_record_sha256) !== revisionEvidence.evidence_sha256
          || lower(revalidationRaw?.original_review_sha256) !== prior.file_sha256
          || lower(revalidationRaw?.original_proposal_sha256) !== oldVersion.sha256) return false;
        const before = fs.readFileSync(path.join(root, oldVersion.path), 'utf8');
        const after = fs.readFileSync(path.join(root, row.current.path), 'utf8');
        return Buffer.from(before.replace(/\r\n/g, '\n')).equals(Buffer.from(after));
      });
      if (!prior || prior.reviewed_sha256 !== revisionEvidence.original_sha256
        || (!closure && !separateClosure)) {
        review.problems.push('revision_issue_closure_unverified');
        review.eligible_current_accept = false;
      }
    }
  }
  row.current_peer_accept = row.reviews.some(v => v.eligible_current_accept);
  const mechanical = row.mechanical_revision;
  const oldAccept = mechanical && row.reviews.find(v => v.matched_version === mechanical.previous_path
    && v.normalized_decision === 'accept' && v.problems.every(p => p === 'not_current_version')
    && mechanical.prior_review_records.some(e => e.path === v.path && lower(e.record_sha256) === v.file_sha256));
  row.mechanical_content_evidence = mechanical && mechanical.new_path === row.current?.path ? {
    previous_content_review: oldAccept?.path ?? null,
    previous_content_review_sha256: oldAccept?.file_sha256 ?? null,
    independent_mechanical_review: mechanical.mechanical_review_path,
    independent_mechanical_review_sha256: mechanical.mechanical_review_sha256,
    reviewer_agent: mechanical.reviewer_agent,
    status: oldAccept && !row.authors.includes(mechanical.reviewer_agent)
      ? 'verified_equivalence_and_previous_content_review' : 'evidence_incomplete',
    note: '旧版本内容复核和新版本机械复验分别记录；不视为旧审查者审过新版本。'
  } : null;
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
  batch.authorship_incomplete_count = rows.filter(v => v.current && !v.authorship_complete).length;
  batch.mechanical_equivalence_with_prior_review_count = rows.filter(v =>
    v.mechanical_content_evidence?.status === 'verified_equivalence_and_previous_content_review').length;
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
if (!process.argv.includes('--report-only')) fs.writeFileSync(previous, JSON.stringify(status, null, 2) + '\n');
console.log(JSON.stringify({ counts: report.counts, by_batch: batchRows,
  source_errors: sourceErrors.length, parse_errors: parseErrors.length, report: rel(path.join(snapshot, 'evidence_report.json')) }, null, 2));
