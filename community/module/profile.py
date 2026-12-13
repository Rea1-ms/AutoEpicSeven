"""Read only the selected plugin profile. Never bind a game database as this mod."""

from pathlib import Path

from alasio.config.table.key import AlasioKeyTable
from alasio.config.table.scan import validate_config_name
from alasio.ext import env

from .config._index.config_generated import ConfigGenerated


def open_profile(name):
    if validate_config_name(name) or not (Path(env.PROJECT_ROOT) / 'config' / f'{name}.db').is_file():
        raise ValueError('Unknown community profile')
    if AlasioKeyTable(name).mod_get() != ConfigGenerated.entry.name:
        raise ValueError('Not a community profile')
    return ConfigGenerated(name, task='CommunityAio')


def authorization_name(config):
    # A user may explicitly select the existing local grant by profile name.
    # Never accept a file path or search other game profiles.
    name = config.cross_get('CommunityAuth', 'CommunityAuth', 'Profile', '').strip() or config.config_name
    if validate_config_name(name) or name in ('.', '..') or '/' in name or '\\' in name or ':' in name:
        raise ValueError('Invalid local authorization name')
    return name
