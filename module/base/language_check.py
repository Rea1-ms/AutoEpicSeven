from collections.abc import Callable


class LanguageCheck:
    """Remember the configured assets language accepted in one resource session."""

    def __init__(self):
        self._accepted: str | None = None

    def run_if_needed(self, lang: str, check: Callable[[], str | None]) -> bool:
        """Return whether the check ran, so navigation can rescan after moving."""
        if self._accepted == lang:
            return False

        # Only a matching result is reusable. A reset during navigation replaces
        # this instance, so even a late result for the same language stays here.
        if check() == lang:
            self._accepted = lang
        return True
