import fs from 'node:fs';
import path from 'node:path';
import crypto from 'node:crypto';
const root=path.resolve('experiments/fixture_naming/存量整理/20261114_01');
const output=path.join(root,'batches/batch_08/cross_issue_revision_audit_20261117.json');
const spec=[
 ['0020','01','fixture_0020_cross_wave_revision_review.json',null,'原作者不可用；当前稿需完整互审'],
 ['0108','03','fixture_0108_cross_issue_revision_review.json','review_root_review_0106_fixture_0108_revision_01.json','同作者其他稿及第三批既有流程缺口须另核'],
 ['0186','04','fixture_0186_cross_wave_revision_review.json',null,'原作者不明，需完整互审'],
 ['0187','04','fixture_0187_names_independent_revision_review.json',null,'数字专项复核绑定第二版，最新第三版仅明确复核姓名及底部；数字内容须核对或复核'],
 ['0188','04','fixture_0188_cross_wave_revision_review.json',null,'原作者不明，需完整互审'],
 ['0189','04','fixture_0189_cross_wave_revision_review.json',null,'原作者不明，需完整互审'],
 ['0213','05','fixture_0213_cross_wave_revision_review.json',null,'原作者不明；既有复核者 review_0211 对新版本的复核未发现，需核实'],
 ['0284','06','fixture_0284_cross_wave_revision_review.json','review_root_author_0283_fixture_0284_revision_01.json','专项通过不代表整图验收'],
 ['0290','06','fixture_0290_cross_issue_revision_review.json','review_root_author_0289_fixture_0290_revision_01.json','同作者及同类范围需核查'],
 ['0299','06','fixture_0299_cross_issue_revision_review.json','review_root_author_0298_fixture_0299_revision_01.json','同作者及同类范围需核查'],
 ['0305','07','fixture_0305_cross_issue_revision_review.json','fixture_0305_by_author_0304_cross_revision_review.json','第二版标注有单独复核；来源元数据待核实，旧冻结失效']
];
const sha=p=>crypto.createHash('sha256').update(fs.readFileSync(p)).digest('hex');
function inspect(file){const p=path.join(root,file); if(!fs.existsSync(p))return {file,exists:false}; const d=JSON.parse(fs.readFileSync(p,'utf8')); const links={}; for(const key of ['image','proposal','revision','observation','issue']){let f=d[key+'_file'];const hash=d[key+'_sha256'];if(!hash)continue;if(!f&&key==='image'&&d.fixture)f=`inputs/${d.fixture}.png`;let q=f?path.resolve(root,f):null;if(q&&!fs.existsSync(q))q=path.join(path.dirname(p),f);links[key]={file:f||null,expected:hash,match:q&&fs.existsSync(q)?sha(q)===hash:null};}return {file,exists:true,sha256:sha(p),reviewer:d.reviewer||null,result:d.result||null,links};}
const rows=spec.map(([id,batch,rev,peer,limitation])=>({fixture:id,issue_revision:inspect(`batches/batch_${batch}/reviews/${rev}`),original_peer_revision:peer?inspect(`batches/batch_${batch}/reviews/${peer}`):null,limitation}));
const result={created_at_utc:new Date().toISOString(),auditor:'/root/audit_cross_issue_completion',scope:'只读文档哈希审计，不看图；未自动判定最新稿、真实身份或过程先后',rows,limitations:['不能把专项通过当作完整互审或最终验收。','未知作者无法证明身份独立；已知身份亦不能单凭文件内容证实实际执行者。','未解析的字段和未写路径的校验值显示 null，不能当作通过。','跨组同类和受影响作者其余稿的审查证据尚不完整；候选关键词筛选无法证明覆盖所有同类画面。']};
fs.writeFileSync(output,JSON.stringify(result,null,2)+'\n',{encoding:'utf8',flag:'wx'});
console.log(JSON.stringify({output,missing:rows.filter(x=>!x.issue_revision.exists||x.original_peer_revision?.exists===false).map(x=>x.fixture),bad:rows.flatMap(x=>[x.issue_revision,x.original_peer_revision].filter(Boolean).flatMap(y=>Object.entries(y.links||{}).filter(([,v])=>v.match===false).map(([k])=>`${x.fixture}:${k}`)))}));
