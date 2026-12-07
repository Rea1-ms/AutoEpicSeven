import fs from 'node:fs';
import path from 'node:path';
import crypto from 'node:crypto';
const root=path.resolve('experiments/fixture_naming/存量整理/20261114_01');
const base=path.join(root,'batches/batch_08');
const out=path.join(base,'cross_issue_completion_audit_20261117.json');
if(fs.existsSync(out)) throw Error('audit output already exists');
const source=path.join(base,'cross_batch_same_issue_candidates_20261117_v3.json');
const data=JSON.parse(fs.readFileSync(source,'utf8'));
const sha=p=>crypto.createHash('sha256').update(fs.readFileSync(p)).digest('hex');
const uniq=[...new Set(data.candidates.map(x=>x.fixture))];
function walk(p){return fs.readdirSync(p,{withFileTypes:true}).flatMap(d=>d.isDirectory()?walk(path.join(p,d.name)):[path.join(p,d.name)]);}
const all=walk(path.join(root,'batches')).filter(p=>p.endsWith('.json'));
const entries=[];
for(const id of uniq){
 const relevant=all.filter(p=>path.basename(p).startsWith(id+'_cross_') && /(?:review|observation)/.test(path.basename(p)));
 const parsed=[];
 for(const p of relevant){try{const d=JSON.parse(fs.readFileSync(p,'utf8')); const checks={};
  for(const key of ['image','observation','proposal','revision','issue']){const expected=d[key+'_sha256']; if(!expected)continue; let f=d[key+'_file']; if(!f && key==='image')f=`inputs/${id}.png`; let q=f?path.resolve(root,f):null; if(q&&!fs.existsSync(q))q=path.join(path.dirname(p),f); checks[key]={expected,file:f||null,match:q&&fs.existsSync(q)?sha(q)===expected:null};}
  parsed.push({file:path.relative(root,p).replaceAll('\\','/'),sha256:sha(p),reviewer:d.reviewer||d.observer||null,author:d.author||null,prior_reviewer:d.prior_reviewer||null,result:d.result||null,checks});
 }catch(e){parsed.push({file:path.relative(root,p),parse_error:String(e)});}}
 entries.push({fixture:id,matched:[...new Set(data.candidates.filter(x=>x.fixture===id).flatMap(x=>x.matched))],records:parsed});
}
const notes=[
'仅根据现有记录、文件和哈希核对；文件存在与身份声明不证明实际看图顺序或历史真实身份。',
'受影响版本须核对对应新稿及原互审者记录；缺少路径字段时不擅自推断绑定。专项复核不代表整图互审或批次验收。',
'原作者身份未明的第1、4、5批样本无法证明复核者与所有历史作者不同；0020 原作者不可用，0186–0189 和 0213 原作者身份缺口保留。',
'0108、0290、0299、0305、0284 有作者修订及原互审者复核记录；0305 的第二版结构化标注与来源仍须最终整合核实。',
'第七批 0305 修订使旧冻结不再代表当前版本，应处理全部问题后重新冻结及抽查。',
'候选由历史及现稿关键词筛选，无法发现未命中或无稿同类图片，也不涵盖所有同作者作品；需依据作者身份和同类场景扩查。',
'第4批原作者身份缺口使同作者范围无法完整确定；需先恢复身份证据，不能按编号猜测。第3、6、7批受影响作者其他作品需以完整作者清单与逐项记录核实，不能以本候选集代替。',
'跨批内容问题涉及多个作者，受影响批次须按规则核查是否触发整批独立重审及问题修订后抽查；不宣布任何批次验收。'
];
const result={created_at_utc:new Date().toISOString(),auditor:'/root/audit_cross_issue_completion',source:'batches/batch_08/cross_batch_same_issue_candidates_20261117_v3.json',source_sha256:sha(source),scope:'只读文件证据审计，不看图片',candidate_count:uniq.length,entries,limitations:notes};
fs.writeFileSync(out,JSON.stringify(result,null,2)+'\n',{encoding:'utf8',flag:'wx'});
console.log(JSON.stringify({out,candidates:uniq.length,missing_review:entries.filter(x=>!x.records.some(y=>/_review\.json$/.test(y.file))).map(x=>x.fixture),missing_observation:entries.filter(x=>!x.records.some(y=>/_observation\.json$/.test(y.file))).map(x=>x.fixture),bad:entries.flatMap(x=>x.records.flatMap(y=>Object.entries(y.checks||{}).filter(([,v])=>v.match===false).map(([k])=>`${x.fixture}:${y.file}:${k}`)))}));
