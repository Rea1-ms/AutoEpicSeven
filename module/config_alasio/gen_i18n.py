"""Import the upstream daily task translations that are also shown in Alasio."""

from pathlib import Path

from alasio.config_dev.gen_index import IndexGenerator
from alasio.config_dev.parse.base import i18n_json_postprocess, read_json_mapping
from alasio.ext.deep import deep_set


class AesIndexGenerator(IndexGenerator):
    @i18n_json_postprocess('daily')
    def daily_i18n(cls, data):
        source = Path(cls.entry.root) / 'module' / 'config' / 'i18n'
        for language in cls.entry.gui_language:
            legacy = read_json_mapping(source / f'{language}.json')
            for group, arg, text in (
                ('RedeemCode', '_info', legacy['Task']['RedeemCode']),
                ('RedeemCodeRuntime', '_info', legacy['RedeemCodeRuntime']['_info']),
                ('LimitedActivity', 'GetRoyalMaidReward', legacy['LimitedActivity']['GetRoyalMaidReward']),
            ):
                deep_set(data, [group, arg, language], {'name': text['name'], 'help': text['help']})
        return data
