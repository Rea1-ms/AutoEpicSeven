import fs from 'node:fs';
import path from 'node:path';
import crypto from 'node:crypto';
import { fileURLToPath } from 'node:url';

const root = path.dirname(fileURLToPath(import.meta.url));
const workers = path.join(root, 'batches/batch_02/workers');
const output = path.join(root, 'batch02_format_revision_evidence_20261115.json');
const sha = bytes => crypto.createHash('sha256').update(bytes).digest('hex');
const relative = file => path.relative(root, file).split(path.sep).join('/');
if (fs.existsSync(output)) throw Error('Evidence file exists; refusing to overwrite');
const plans = [];
for (let id = 51; id <= 100; id++) {
  const sample = `fixture_${String(id).padStart(4, '0')}`;
  const folder = path.join(workers, sample);
  const names = fs.readdirSync(folder).filter(n => n === 'proposal.json' || /^revision_\d{2}\.json$/.test(n)).sort();
  if (!names.length) throw Error(`Missing current version: ${sample}`);
  const oldPath = path.join(folder, names.at(-1));
  const oldBytes = fs.readFileSync(oldPath);
  const original = oldBytes.toString('utf8');
  if (!Buffer.from(original, 'utf8').equals(oldBytes)) throw Error(`Invalid UTF-8: ${sample}`);
  if (original.startsWith('\uFEFF')) throw Error(`Unexpected BOM; refusing non-newline repair: ${sample}`);
  const normalized = original.replace(/\r\n/g, '\n').replace(/\r/g, '\n').replace(/\n*$/, '') + '\n';
  if (normalized === original) continue;
  if (JSON.stringify(JSON.parse(original)) !== JSON.stringify(JSON.parse(normalized))) throw Error(`Content changed: ${sample}`);
  const prior = names.at(-1).match(/^revision_(\d{2})\.json$/);
  const next = prior ? Number(prior[1]) + 1 : 1;
  if (next > 99) throw Error(`Revision overflow: ${sample}`);
  const newPath = path.join(folder, `revision_${String(next).padStart(2, '0')}.json`);
  if (fs.existsSync(newPath)) throw Error(`Revision exists: ${sample}`);
  plans.push({ sample, oldPath, newPath, oldBytes, newBytes: Buffer.from(normalized, 'utf8') });
}
const records = [];
for (const item of plans) {
  if (!fs.readFileSync(item.oldPath).equals(item.oldBytes)) throw Error(`Current version changed during preflight: ${item.sample}`);
  fs.writeFileSync(item.newPath, item.newBytes, { flag: 'wx' });
  const reread = fs.readFileSync(item.newPath);
  if (!reread.equals(item.newBytes)) throw Error(`Written bytes mismatch: ${item.sample}`);
  records.push({ sample_id: item.sample, previous_path: relative(item.oldPath), previous_sha256: sha(item.oldBytes),
    new_path: relative(item.newPath), new_sha256: sha(reread), operator_agent: '/root/format_batch02',
    method: '仅将实际 CRLF 和 CR 换行改为 LF，末尾调整为恰好一个 LF；其余字节不变。',
    parsed_json_equal: JSON.stringify(JSON.parse(item.oldBytes.toString('utf8'))) === JSON.stringify(JSON.parse(reread.toString('utf8'))),
    byte_normalization_equal: item.oldBytes.toString('utf8').replace(/\r\n/g, '\n').replace(/\r/g, '\n').replace(/\n*$/, '') + '\n' === reread.toString('utf8'),
    review_note: '旧复核绑定旧哈希，不代表审查者复核了新版本；需按规则保留机械复验证据并重新核对当前版本。' });
}
fs.writeFileSync(output, JSON.stringify({ created_at_utc: new Date().toISOString(), operator_agent: '/root/format_batch02', records }, null, 2) + '\n', { flag: 'wx' });
console.log(JSON.stringify({ count: records.length, sample_ids: records.map(r => r.sample_id), evidence: relative(output) }, null, 2));
