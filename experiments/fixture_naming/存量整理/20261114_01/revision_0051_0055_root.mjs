import fs from 'node:fs';
import crypto from 'node:crypto';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const root = path.dirname(fileURLToPath(import.meta.url));
const hash = b => crypto.createHash('sha256').update(b).digest('hex');
const changes = {
  '0051': ['dimensional_exploration_comet_temple_outer_area_observatory_restart_choice_01.png', '彗星神殿外围区域的观测装置画面，提供再次投入硬币或离开的选项。', ['左上角标题为“彗星神殿：外围区域”。', '中央显示带齿轮的观测装置插画。', '文字写投入硬币后，观测装置内部有东西亮起耀眼的光。', '左侧选项为“投入硬币，再次启动。”，说明消耗70个次元碎片，有60%的几率获得观测站望远镜镜片。', '右侧选项为“不投硬币，直接离开。”。', '左侧显示英雄3和战利品3。']],
  '0052': ['dimensional_exploration_comet_temple_outer_area_observatory_coin_insufficient_01.png', '彗星神殿外围区域的观测装置画面，投入硬币选项显示次元碎片不足。', ['左上角标题为“彗星神殿：外围区域”。', '中央显示观测装置，顶部提示“可惜未能成功。”。', '说明文字写投入硬币后，装置内部的光芒变得更加强烈。', '左侧“投入硬币，观察结果。”选项显示“次元碎片不足”，说明消耗100个次元碎片，有100%的几率获得观测站望远镜镜片。', '右侧选项为“不投硬币，直接离开。”。', '左侧显示英雄3和战利品3。']],
  '0053': ['dimensional_exploration_comet_temple_outer_area_observatory_evacuation_story_01.png', '彗星神殿外围区域画面，文字叙述探查队从崩塌的观测站撤离。', ['左上角标题为“彗星神殿：外围区域”。', '中央显示带齿轮的观测仪器和星空背景。', '剧情文字叙述探查队从崩塌的观测站撤离，循着洒落的星光走出观测站。', '左侧显示英雄3和战利品3。']],
  '0054': ['dimensional_exploration_comet_temple_outer_area_flower_fading_evacuation_story_01.png', '彗星神殿外围区域的花朵剧情画面，文字叙述队员获得力量、花瓣光芒暗淡及探查队撤离。', ['左上角标题为“彗星神殿：外围区域”。', '中央插图是一朵发出蓝绿色光芒的花。', '剧情文字叙述陌生气息渗入靠近的探查队员体内，更强大的力量在体内萦绕。', '文字描述蓝色花瓣光芒逐渐暗淡，探查队小心撤离以免伤到花。', '左侧可见英雄3和战利品入口。']],
  '0055': ['dimensional_exploration_comet_temple_outer_area_supplies_or_bury_remains_choice_01.png', '彗星神殿外围区域的事件选择画面，提供拿走补给品或收殓遗骸的选项。', ['顶部标题显示“彗星神殿：外围区域”。', '中央插图为地面上的背包、骷髅头和棍棒。', '说明文字显示无主的背包与破旧地图散落在地，探险家没能回来但痕迹仍留在这里。', '底部选项为“拿走补给品。”和“收殓遗骸。”。', '拿走补给品的选项说明所有英雄生命值降低25%，获得探险家指南针；收殓遗骸选项旁显示经验100。', '左侧显示英雄3和战利品2。']]
};
for (const [id, [name, description, facts]] of Object.entries(changes)) {
  const dir = path.join(root, 'batches', 'batch_02', 'workers', `fixture_${id}`);
  const old = path.join(dir, 'revision_01.json');
  const next = path.join(dir, 'revision_02.json');
  const evidence = path.join(dir, 'revision_02_evidence.json');
  if (fs.existsSync(next) || fs.existsSync(evidence)) throw Error(`destination exists: ${id}`);
  const oldBytes = fs.readFileSync(old);
  const proposal = JSON.parse(oldBytes.toString('utf8'));
  proposal.proposed_name = name;
  proposal.description_zh = description;
  proposal.visible_facts = facts;
  proposal.uncertain = ['无法仅凭此帧确认后续操作及结果。'];
  proposal.revision_of = 'revision_01.json';
  proposal.revision_reason = '根据独立互审意见和中性输入画面修正描述及遗漏的可见事实。';
  proposal.revision_author_agent = '/root/revision_0051';
  proposal.status = '待非作者复核';
  const data = Buffer.from(JSON.stringify(proposal, null, 2) + '\n');
  const review = path.join(root, 'batches', 'batch_02', 'reviews', `review_root_review_0051_fixture_${id}.json`);
  const img = path.join(root, 'inputs', `fixture_${id}.png`);
  const proof = {sample_id: `fixture_${id}`, revision_author_agent: '/root/revision_0051', input_path: `inputs/fixture_${id}.png`, input_sha256: hash(fs.readFileSync(img)), previous_path: `batches/batch_02/workers/fixture_${id}/revision_01.json`, previous_sha256: hash(oldBytes), revision_path: `batches/batch_02/workers/fixture_${id}/revision_02.json`, revision_sha256: hash(data), review_path: `batches/batch_02/reviews/review_root_review_0051_fixture_${id}.json`, review_sha256: hash(fs.readFileSync(review)), basis: '对照中性输入图片及互审意见修订，旧稿保留。'};
  fs.writeFileSync(next, data, {flag:'wx'});
  fs.writeFileSync(evidence, JSON.stringify(proof, null, 2) + '\n', {flag:'wx'});
}
