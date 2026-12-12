"""Remember a confirmed tool-owned speed lock across workshop runs."""

import json
from hashlib import sha256
from pathlib import Path

import cv2

from deploy.Windows.atomic import atomic_read_text, atomic_write


class SpeedLockReceipt:
    def __init__(self, account, serial, package, directory=Path("config/equipment_reroll")):
        scope = json.dumps([account, serial, package]).encode()
        self.path = directory / (sha256(scope).hexdigest() + ".txt")

    @staticmethod
    def fingerprint(policy, snapshot, image):
        """Match the selected craft as well as the confirmed row positions and balance."""
        state = [
            [(t.kind, t.value) for t in policy.configured_targets],
            [(s.kind, s.value) for s in snapshot.current], snapshot.locked, snapshot.points,
        ]
        digest = sha256(json.dumps(state).encode())
        # Equipment portrait, slot, main stat and set surround the crafting wheel.
        # Use the foreground shapes; the background animates between otherwise identical frames.
        for x, y, right, bottom, size in (
            (1018, 365, 1103, 449, 16), (1167, 383, 1205, 429, 8),
            (1041, 514, 1083, 558, 8), (1038, 256, 1083, 304, 8),
        ):
            gray = cv2.cvtColor(image[y:bottom, x:right], cv2.COLOR_RGB2GRAY)
            tile = cv2.resize(gray, (size, size), interpolation=cv2.INTER_AREA)
            if int(tile.max()) - int(tile.min()) < 32:
                return None
            digest.update((tile > tile.mean()).tobytes())
        return digest.hexdigest()

    def matches(self, policy, snapshot, image):
        saved = atomic_read_text(str(self.path), errors="replace")
        return bool(saved) and saved == self.fingerprint(policy, snapshot, image)

    def record(self, policy, snapshot, image, *, locked):
        key = self.fingerprint(policy, snapshot, image) if locked else None
        atomic_write(str(self.path), key or "")
