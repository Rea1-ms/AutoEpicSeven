"""Packaged editions manage updates outside the framework; keep desktop IPC intact."""
import os
from pathlib import Path

for name in ('ASAR', 'EXE', 'CWD', 'ARGV'):
    os.environ.pop('ALASIO_APP_' + name, None)

# Executed in the supervisor and in its multiprocessing spawn children.
# Override the process policy, not deploy.yaml (which belongs to the user).
from alasio.backport.patch import patch_startup

patch_startup()

# Spawn re-executes the launcher before importing the backend or repair entry.
if __name__ in ('__main__', '__mp_main__'):
    from game_plugins import register_bundled_mods

    register_bundled_mods()

from alasio.backend.app.restart.update_check import UpdateCheck


def installed_schedule(self):
    self.auto = False


UpdateCheck.load_schedule = installed_schedule
if __name__ == '__main__':
    root = Path(__file__).resolve().parent
    if (root / 'AES-alasio.sha256').is_file():
        # Persist the same loopback host and channel used by Electron on
        # first launch. Never replace an existing deployment or password.
        config = root / 'config'
        if not (config / 'deploy.yaml').exists():
            with (config / 'deploy.yaml').open('xb') as target:
                target.write((config / 'deploy.template.yaml').read_bytes())
    os.environ['ALASIO_BROWSER_TITLE'] = 'AES'
    from alasio.backend.backend import BackendWithSupervisor
    BackendWithSupervisor().multiprocessing_freeze_support().run_gui(root=str(Path(__file__).resolve().parent))
