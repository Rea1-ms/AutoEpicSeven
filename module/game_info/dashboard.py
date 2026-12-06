"""Public game information and task counters displayed by the Alasio overview."""

import json
from functools import lru_cache
from pathlib import Path

from module.config.server import SERVER_FAMILY_CN
from module.game_info.catalog import SERVER_FAMILIES, aware_time, load_info
from module.game_info.redeem_codes import load_redeem_codes
from module.runtime_events import PROGRESS_STATES, RuntimeEvents

_LANGUAGES = ('zh-CN', 'en-US', 'ja-JP', 'zh-TW')
_REDEMPTION_URL = 'https://epic7.onstove.com/en/coupon'
_CODE_REDEEMED = ('已兑换', 'Redeemed', '交換済み', '已兌換')
_CODE_NOT_FOUND = ('游戏提示兑换码不存在', 'Code not found in game', 'ゲーム内でコードが見つかりません', '遊戲提示兌換碼不存在')
_CODE_RECORD_UNAVAILABLE = ('无法读取兑换记录', 'Redemption record unavailable', '交換記録を読み込めません', '無法讀取兌換紀錄')
_METRICS = {
    'Arena': ('battles',),
    'Gacha': ('summons',),
    'SanctuaryMonthly': ('deposits', 'purifies_remaining'),
    'AutomatonTower': ('floor',),
    'Episode': ('stages',),
    'DimensionalExploration': ('runs',),
    'EquipmentReroll': ('points',),
    'SecretShop': ('refreshes', 'covenant', 'mystic'),
}
_METRIC_LABELS = {
    'battles': ('已结算场数', 'Battles settled', '戦闘完了数', '已結算場數'),
    'summons': ('已召唤次数', 'Summons', '召喚回数', '已召喚次數'),
    'deposits': ('已存格数', 'Deposit slots filled', '保管済みの枠', '已存格數'),
    'purifies_remaining': ('可净化次数', 'Purifications remaining', '残りの浄化回数', '可淨化次數'),
    'floor': ('当前楼层', 'Current floor', '現在の階層', '目前樓層'),
    'stages': ('已完成剧情节点', 'Story nodes completed', 'クリア済みのステージ', '已完成劇情節點'),
    'runs': ('已结算轮数', 'Runs settled', '完了した周回', '已結算輪數'),
    'points': ('已消耗点数', 'Points spent', '消費ポイント', '已消耗點數'),
    'refreshes': ('已刷新次数', 'Refreshes', '更新回数', '已刷新次數'),
    'covenant': ('圣约书签购买次数', 'Covenant Bookmark purchases', '聖約の栞の購入回数', '聖約書籤購買次數'),
    'mystic': ('神秘奖牌购买次数', 'Mystic Medal purchases', '神秘メダルの購入回数', '神秘獎牌購買次數'),
}


@lru_cache(maxsize=4)
def _translations(lang):
    # Both interfaces display the same public records and task names.
    path = Path(__file__).resolve().parents[1] / 'config' / 'i18n' / f'{lang}.json'
    return json.loads(path.read_text(encoding='utf-8'))


def _calendar(root, now, labels):
    try:
        periods = load_info(root / 'module' / 'game_info' / 'data.yaml').periods
    except (OSError, ValueError):
        return [{'title': labels['Unavailable'], 'rows': []}]

    def row(period, *, history=False):
        parts = [f'{period.start:%Y-%m-%d %H:%M} – {period.end:%Y-%m-%d %H:%M} UTC+8']
        if history:
            parts.append(labels[period.server_family])
        else:
            parts.append(labels['Upcoming' if now < period.start else 'Ongoing'])
        if period.inferred:
            parts.append(labels['Estimated'])
        return {
            'title': period.name,
            'detail': ' · '.join(parts),
            'start_epoch_ms': int(period.start.timestamp() * 1000),
            'end_epoch_ms': int(period.end.timestamp() * 1000),
            'estimated': period.inferred,
        }

    groups = []
    for family in SERVER_FAMILIES:
        current = sorted(
            (p for p in periods if p.end > now and p.server_family == family),
            key=lambda p: (p.start, p.end, p.name),
        )
        if current:
            groups.append({'title': labels[family], 'rows': [row(p) for p in current]})
    if not groups:
        groups.append({'title': labels['Empty'], 'rows': []})
    history = sorted((p for p in periods if p.end <= now), key=lambda p: p.end, reverse=True)
    if history:
        groups.append({'title': labels['History'], 'collapsed': True,
                       'rows': [row(p, history=True) for p in history]})
    return groups


def _code_row(code, labels, lang_index, results):
    detail = f'{labels["Expires"]} · {code.expires_at:%Y-%m-%d %H:%M:%S}'
    row = {'title': code.code, 'detail': detail, 'copy': code.code}
    if results is None:
        return row
    receipt = results.get(code.code, {})
    if not isinstance(receipt, dict):
        row['detail'] = f'{detail} · {_CODE_RECORD_UNAVAILABLE[lang_index]}'
        return row
    row.update(check_id=code.check_id, checked=code.is_redeemed(results), check_label=_CODE_REDEEMED[lang_index])
    if code.server == SERVER_FAMILY_CN and receipt.get('status') == 'not_found':
        row['detail'] = f'{detail} · {_CODE_NOT_FOUND[lang_index]}'
    return row


def _codes(root, now, labels, lang_index, results):
    groups = []
    try:
        codes = load_redeem_codes(root / 'data' / 'redeem_codes.json', now=now)
    except (OSError, TypeError, ValueError):
        groups.append({'title': labels['Unavailable'], 'rows': []})
    else:
        for family in SERVER_FAMILIES:
            rows = [_code_row(code, labels, lang_index, results) for code in codes if code.server == family]
            if rows:
                groups.append({'title': labels[family], 'rows': rows})
        if not groups:
            groups.append({'title': labels['Empty'], 'rows': []})
    groups.append({'title': '', 'rows': [{'title': labels['Redeem'], 'url': _REDEMPTION_URL}]})
    return groups


def _redeem_profile(config_name):
    from alasio.config.table.base import AlasioConfigDB
    from alasio.config.table.key import AlasioKeyTable
    from alasio.config.table.scan import validate_config_name

    from module.config_alasio.const import entry
    from module.config_alasio.task_config import TaskConfig

    # TaskConfig may initialize a new database. The overview may only open an
    # existing profile still bound to this game after a rename or removal.
    if (validate_config_name(config_name)
            or not Path(AlasioConfigDB.config_file(config_name)).is_file()
            or AlasioKeyTable(config_name).mod_get() != entry.name):
        raise ValueError('Redemption profile is unavailable')
    return TaskConfig(config_name, task='RedeemCode')


def set_code_checked(root, config_name, check_id, checked):
    from module.config_alasio.adapter import ConfigAdapterError

    if type(checked) is not bool:
        raise ValueError('Invalid redemption checkbox state')
    now = aware_time()
    codes = load_redeem_codes(Path(root) / 'data' / 'redeem_codes.json', now=now)
    code = next((code for code in codes if code.check_id == check_id), None)
    if code is None:
        raise ValueError('Redemption code is no longer available')
    profile = _redeem_profile(config_name)
    if code.server == SERVER_FAMILY_CN:
        fields = {'status': 'manual' if checked else 'pending', 'checked_at': now.isoformat()}
    else:
        fields = {'oversea_checked': checked}
    try:
        profile.write_receipt('RedeemCodeRuntime', 'Results', (code.code,), fields, merge=True)
    except ConfigAdapterError as exc:
        raise ValueError('Cannot update this redemption record') from exc


def sections(root, lang, *, config_name=None):
    lang = lang if lang in _LANGUAGES else 'en-US'
    texts = _translations(lang)['Gui']
    root, now = Path(root), aware_time()
    results = None
    if config_name is not None:
        from msgspec import DecodeError

        from module.config_alasio.adapter import ConfigAdapterError

        try:
            profile = _redeem_profile(config_name)
            results = profile.read_receipt('RedeemCodeRuntime', 'Results', default={})
        except (ConfigAdapterError, DecodeError, ValueError):
            # A damaged receipt field or a profile renamed since subscription
            # cannot make public dates and codes unavailable to the player.
            pass
    lang_index = _LANGUAGES.index(lang)
    codes = _codes(root, now, texts['RedeemCodes'], lang_index, results)
    if config_name is not None and results is None:
        codes.append({'title': _CODE_RECORD_UNAVAILABLE[lang_index], 'rows': []})
    return {'sections': [
        {'title': texts['MenuDevelop']['ActivityCalendar'],
         'timezone_offset_minutes': int(now.utcoffset().total_seconds() // 60),
         'groups': _calendar(root, now, texts['ActivityCalendar'])},
        {'title': texts['MenuDevelop']['RedeemCodes'], 'groups': codes},
    ]}


def progress(root, config_name, lang):
    event = RuntimeEvents(Path(root) / 'log' / 'runtime-events.sqlite3').get_progress(config_name)
    if event is None or event['state'] not in PROGRESS_STATES:
        return None
    lang = lang if lang in _LANGUAGES else 'en-US'
    names = _translations(lang)['Task']
    # Only registered task names and their own numeric counters leave the worker.
    task = event['task'] if event['task'] in names else ''
    detail = event.get('task_detail')
    detail = detail if isinstance(detail, dict) else {}
    values = detail.get('metrics')
    values = values if isinstance(values, dict) else {}
    metrics = []
    for key in _METRICS.get(task, ()):
        pair = values.get(key)
        if not isinstance(pair, (list, tuple)) or len(pair) != 2:
            continue
        current, total = pair
        if type(current) is not int or current < 0:
            continue
        if total is not None and (type(total) is not int or total <= 0):
            continue
        metrics.append({'label': _METRIC_LABELS[key][_LANGUAGES.index(lang)], 'current': current, 'total': total})
    return {
        'task': task, 'label': names[task]['name'] if task else '', 'state': event['state'],
        'completed': event['completed'], 'total': event['total'],
        'standalone': bool(task) and detail.get('standalone') is True, 'metrics': metrics,
    }
