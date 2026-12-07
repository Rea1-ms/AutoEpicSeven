import fs from 'node:fs';
import crypto from 'node:crypto';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
const root = path.dirname(fileURLToPath(import.meta.url));
const hash = b => crypto.createHash('sha256').update(b).digest('hex');
const updates = {
  '0251': ['equipment_reroll_speed_locked_scores_26_23_01.png', '钢铁工坊的副能力值比较界面，两侧速度为3且显示闭锁图标，装备分数分别为26和23。', ['页面标题显示“钢铁工坊”。','左右两栏效果命中均为12%，速度均为3并显示闭锁图标。','左侧装备分数26，右侧装备分数23。','右侧显示持有点数90,293。','底部显示“保留”“替换”和“变更副能力值”按钮。'], ['锁形图标的具体交互规则无法仅凭截图确认。','无法确认按钮操作后的结果。']],
  '0252': ['equipment_reroll_scores_26_30_hp8_speed_locked_01.png', '钢铁工坊的副能力值比较界面，左侧装备分数26、右侧30，右侧显示生命值8%及速度锁定图标。', ['页面标题显示“钢铁工坊”。','左右两栏效果命中均为12%，装备分数分别为26和30。','右栏效果抗性7%和速度3旁显示闭锁图标，生命值为8%。','右侧显示持有点数90,143。','底部显示“保留”“替换”和“变更副能力值”控件。'], ['无法仅凭图像确定锁定图标的具体交互规则。','无法确定右侧副能力值是否已最终应用。']],
  '0253': ['main_lobby_tavern_derang_shop_entry_visible_01.png', '主界面的酒馆场景，显示德朗商店及左右两侧功能入口。', ['画面中央为角色和酒馆场景。','左侧显示圣域、秘密商店、史诗通行券和活动入口。','右侧显示 Episode、支线故事、战斗、竞技场、召唤和商店入口。','右下角可见德朗商店入口。','顶部显示多项资源计数及通知图标。'], ['左上角区域被黑色遮挡，无法确认遮挡内容。','无法仅凭画面确认服务器及各入口的点击结果。']],
  '0254': ['orbis_guide_daily_energy_core_arena_zero_progress_01.png', '欧勒毕斯指南三姐妹日记中，行动力、光谱核心及竞技场每日任务进度均为零。', ['左侧“三姐妹日记”标签选中，顶部显示25。','10和20刻度的宝箱旁各有橙色圆点。','使用行动力任务进度为0/50，使用光谱核心为0/1，进行竞技场为0/5。','各任务旁显示奖励图标和“前往”按钮，底部部分显示誓约召唤。'], ['无法从单帧确定其他未显示的任务或宝箱领取状态。']],
  '0255': ['orbis_guide_daily_arena_summon_forest_zero_progress_01.png', '欧勒毕斯指南三姐妹日记中，竞技场、誓约召唤和培育精灵之花每日任务进度均为零。', ['左侧“三姐妹日记”标签选中，顶部显示25。','10和20刻度的宝箱旁各有橙色圆点。','进行竞技场进度为0/5，誓约召唤及培育精灵之花均为0/1。','三个任务旁显示奖励图标和“前往”按钮。'], ['无法从单帧确定其他未显示的任务或宝箱领取状态。']]
};
for (const [id, [name, desc, facts, uncertain]] of Object.entries(updates)) {
  const dir = path.join(root, 'batches', 'batch_06', 'workers', `fixture_${id}`);
  const prior = id === '0251' ? 'revision_01.json' : 'proposal.json';
  const next = id === '0251' ? 'revision_02.json' : 'revision_01.json';
  const priorBytes = fs.readFileSync(path.join(dir, prior));
  const reviewPath = path.join(root, 'batches', 'batch_06', 'reviews', `review_root_review_0251_fixture_${id}.json`);
  const reviewBytes = fs.readFileSync(reviewPath); const review = JSON.parse(reviewBytes);
  const input = fs.readFileSync(path.join(root, 'inputs', `fixture_${id}.png`));
  if (hash(priorBytes) !== review.proposal_sha256 || hash(input) !== review.image_sha256) throw Error(`hash mismatch ${id}`);
  const previous = JSON.parse(priorBytes);
  const data = {sample_id:`fixture_${id}`, proposed_name:name, description_zh:desc, visible_facts:facts, uncertain, confidence:previous.confidence, revision_of:prior, revision_reason:'根据独立互审和图片修正可见状态及无依据推断。', revision_author_agent:'/root/revision_0251', status:'待原复核者复核'};
  const bytes = Buffer.from(JSON.stringify(data,null,2)+'\n');
  fs.writeFileSync(path.join(dir,next),bytes,{flag:'wx'});
  const evidence = {sample_id:data.sample_id, revision_author_agent:'/root/revision_0251', prior_path:prior, prior_sha256:hash(priorBytes), revision_path:next, revision_sha256:hash(bytes), image_sha256:hash(input), review_path:path.relative(root,reviewPath).replaceAll('\\','/'), review_sha256:hash(reviewBytes), process_deviation:'本次由新代理修订，非历史原作者；原作者身份及旧版本恢复证据另行核对。'};
  fs.writeFileSync(path.join(dir,next.replace('.json','_evidence.json')),JSON.stringify(evidence,null,2)+'\n',{flag:'wx'});
}
