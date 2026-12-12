"""Process-wide state shared by resource cleanup and main-page navigation.

Completion means navigation has accepted the configured assets language,
not that the in-game text was recognized. Keep it across consecutive tasks.
A full resource release (including set_lang) starts a new check without
importing task pages before their server-specific routes are needed.
"""

completed = False
