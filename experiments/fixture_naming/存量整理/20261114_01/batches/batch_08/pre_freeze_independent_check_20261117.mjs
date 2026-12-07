import fs from 'node:fs';
import path from 'node:path';
import crypto from 'node:crypto';
const root=path.resolve('experiments/fixture_naming/存量整理/20261114_01'),rp='checkpoints/2026-11-16T16-55-53-762Z/evidence_report.json';
const read=p=>fs.readFileSync(path.join(root,p)), sha=b=>crypto.createHash('sha256').update(b).digest('hex');
const reportBytes=read(rp),report=JSON.parse(reportBytes),samples=report.samples.filter(s=>s.batch_id==='batch_08');
const issues=[],results=[];const fmt=b=>!b.subarray(0,3).equals(Buffer.from([0xef,0xbb,0xbf]))&&!b.includes(13)&&b.at(-1)===10&&b.at(-2)!==10;
if(samples.length!==50||report.source_errors.length||report.parse_errors.length)issues.push('report incomplete');
for(const s of samples){
 const problems=[]; const p=s.current, imagePath=`inputs/${s.sample_id}.png`, ib=read(imagePath),pb=read(p.path), obj=JSON.parse(pb);
 if(sha(ib)!==s.source_sha256||sha(pb)!==p.sha256||!fmt(pb)||!s.current_peer_accept||!s.authorship_complete||s.errors.length)problems.push('input/proposal/report status');
 const n=obj.proposed_name,dir=path.posix.dirname(p.path),pairdir=s.sample_id==='fixture_0375'?`${dir}/revision_01`:dir,img=`${pairdir}/${n}`,ann=`${pairdir}/${n?.replace(/\.png$/i,'.json')}`;
 let ab,cb;
 try{ab=read(ann);cb=read(img)}catch{problems.push('matching image/annotation missing');}
 if(ab&&cb){const data=JSON.parse(ab); if(!fmt(ab)||sha(cb)!==s.source_sha256)problems.push('annotation format or image mismatch'); for(const k of ['sample_id','proposed_name','description_zh','visible_facts','uncertain','confidence'])if(JSON.stringify(obj[k])!==JSON.stringify(data[k])||obj[k]===undefined)problems.push(`annotation field ${k}`);}
 const accepted=s.reviews.filter(r=>r.eligible_current_accept&&!r.formatting.bom&&!r.formatting.cr&&r.formatting.exactly_one_final_lf);
 if(!accepted.length)problems.push('no format-valid current review');
 for(const r of accepted)if(sha(read(r.path))!==r.file_sha256||r.reviewed_sha256!==p.sha256||s.authors.includes(r.reviewer_agent)||s.revision_authors.includes(r.reviewer_agent))problems.push('review identity/hash');
 for(const r of s.revision_evidence)if(r.evidence_path&&r.evidence_sha256&&sha(read(r.evidence_path))!==r.evidence_sha256)problems.push('revision evidence changed');
 if(problems.length)issues.push({sample_id:s.sample_id,problems});
 results.push({sample_id:s.sample_id,input_path:imagePath,image_sha256:s.source_sha256,proposal_path:p.path,proposal_sha256:p.sha256,annotation_path:ann,annotation_sha256:ab?sha(ab):null,copy_image_path:img,copy_image_sha256:cb?sha(cb):null,author:s.original_author,revision_authors:s.revision_authors,all_recorded_reviewers:[...new Set(s.reviews.map(r=>r.reviewer_agent).filter(Boolean))],accepted_reviews:accepted.map(r=>({path:r.path,sha256:r.file_sha256,reviewer:r.reviewer_agent})),revision_evidence:s.revision_evidence,problems});
}
const m='batches/batch_08/audit_20261117_independent_mechanical_verification.json',mb=read(m),mechanical=JSON.parse(mb);
if(mechanical.binding?.review_binds_normalized_observation!==false||mechanical.normalization?.some(x=>!x.strict_crlf_to_lf_only||!x.declared_hashes_match||!x.parsed_values_equal))issues.push('0361 mechanical verification incomplete');
const output={created_at_utc:new Date().toISOString(),report:{path:rp,sha256:sha(reportBytes)},mechanical_0361:{path:m,sha256:sha(mb),limitation:'规范化复核仍绑定原观察哈希，独立核验确认原观察与规范副本仅换行不同；不能称复核直接绑定规范观察。'},samples:results,issues,scope:'仅检查已有证据、格式和文件对应，不是看图抽查或最终验收。'};
const dest=path.join(root,'batches/batch_08/pre_freeze_independent_check_20261117_v2.json');fs.writeFileSync(dest,JSON.stringify(output,null,2)+'\n',{flag:'wx'});
console.log(JSON.stringify({path:dest,count:results.length,issues},null,2));
