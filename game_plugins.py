"""Register bundled mods before Alasio builds the loader in each spawn process."""


def register_bundled_mods():
    # The pinned release imports this tuple by value in its loader. Configure
    # the declaration module before that import, without creating a loader:
    # the backend and the repair worker have not set their project root yet.
    from alasio.config.entry import mod_entry

    if 'community' not in mod_entry.MOD_FOLDERS:
        mod_entry.MOD_FOLDERS = (*mod_entry.MOD_FOLDERS, 'community')
