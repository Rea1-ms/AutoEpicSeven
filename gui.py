"""Compatibility launcher for the Alasio backend."""

from alasio.backport.patch import patch_startup

patch_startup()

# Spawn re-executes the launcher before importing the backend or repair entry.
if __name__ in ('__main__', '__mp_main__'):
    from game_plugins import register_bundled_mods

    register_bundled_mods()


if __name__ == "__main__":
    import os

    os.environ["ALASIO_BROWSER_TITLE"] = "AES"

    from alasio.backend.backend import BackendWithSupervisor

    supervisor = BackendWithSupervisor().multiprocessing_freeze_support()
    supervisor.run_gui(root=os.path.dirname(os.path.abspath(__file__)))
