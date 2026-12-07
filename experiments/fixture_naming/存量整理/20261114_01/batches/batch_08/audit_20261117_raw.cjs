const fs = require('fs'), path = require('path'), crypto = require('crypto');
const base = path.resolve('experiments/fixture_naming/存量整理/20261114_01');
const old = JSON.parse(fs.readFileSync(path.join(base,'checkpoints/2026-11-16T16-31-29-795Z/evidence_report.json')));
const hash = b => crypto.createHash('sha256').update(b).digest('hex');
const read = p => fs.readFileSync(p);
const json = p => JSON.parse(read(p));
const fmt = b => ({bom:b.subarray(0,3).equals(Buffer.from([239,187,191])),cr:b.includes(13),one_final_lf:b.at(-1)===10 && b.at(-2)!==10});
const result=[];
for (const a of old.samples.filter(s=>s.batch_id==='batch_08')) {
 const id=a.sample_id, image=read(path.join(base,'inputs',id+'.png')), imageHash=hash(image), worker=path.join(base,'batches/batch_08/workers',id), p=path.join(base,a.current.path), pb=read(p), doc=JSON.parse(pb), names=fs.readdirSync(worker,{recursive:true}).map(String), pngs=names.filter(n=>n.endsWith('.png'));
 const copies=pngs.map(n=>({path:n,sha256:hash(read(path.join(worker,n))),matches_input:hash(read(path.join(worker,n)))===imageHash}));
 const reported=Object.entries(doc).filter(([k])=>/^(source_image_sha256|image_sha256|source_sha256)$/.test(k));
 let pair=names.filter(n=>n.endsWith('.json')&&path.basename(n)===String(doc.proposed_name||'').replace(/\.png$/,'.json')).map(n=>({path:n,format:fmt(read(path.join(worker,n))),sha256:hash(read(path.join(worker,n)))}));
 const reviews=a.reviews.filter(r=>!r.path.endsWith('_observation.json')).map(r=>{const d=json(path.join(base,r.path));const oh=d.observation_sha256;const observation=names; const dir=path.join(base,'batches/batch_08/reviews'); const obs=fs.readdirSync(dir).filter(n=>n.includes(id)&&n.includes('observation')).map(n=>({path:n,sha256:hash(read(path.join(dir,n)))}));return {path:r.path,reviewer:r.reviewer_agent,problems:r.problems,review_sha256:r.file_sha256,image_sha256:d.image_sha256||d.source_image_sha256||null,image_matches:(d.image_sha256||d.source_image_sha256)===imageHash,observation_sha256:oh||null,observation_match:obs.some(o=>o.sha256===oh),proposal_sha256:r.reviewed_sha256,proposal_current:r.reviewed_sha256===hash(pb),format:fmt(read(path.join(base,r.path)))};});
 result.push({id,state:a.state,errors:a.errors,author:a.original_author,authorship_complete:a.authorship_complete,revision_authors:a.revision_authors,image_sha256:imageHash,current_sha256:hash(pb),current_format:fmt(pb),reported_image_hashes:reported,copies,current_name:doc.proposed_name||null,matching_annotations:pair,reviews});
}
const out={created_at_utc:new Date().toISOString(),basis:'checkpoints/2026-11-16T16-31-29-795Z/evidence_report.json',scope:'batch_08; no source names or business code',samples:result};
const target=path.join(base,'batches/batch_08/audit_20261117_raw.json'); fs.writeFileSync(target,JSON.stringify(out,null,2)+'\n',{flag:'wx'});
console.log(JSON.stringify({report:target,bad_copies:result.filter(x=>!x.copies.length||x.copies.some(c=>!c.matches_input)).map(x=>x.id),missing_annotations:result.filter(x=>!x.matching_annotations.length).map(x=>x.id),bad_reviews:result.flatMap(x=>x.reviews.filter(y=>y.proposal_current&&(!y.image_matches||!y.observation_match)).map(y=>[x.id,y.path,y.image_matches,y.observation_match])),bad_source:result.filter(x=>x.reported_image_hashes.some(y=>y[1]!==x.image_sha256)).map(x=>[x.id,x.image_sha256,x.reported_image_hashes]),bad_format:result.filter(x=>x.current_format.cr||x.current_format.bom||!x.current_format.one_final_lf).map(x=>x.id)},null,2));
