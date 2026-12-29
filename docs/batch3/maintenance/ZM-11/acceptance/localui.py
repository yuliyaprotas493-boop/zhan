"""Session adapter for the frozen ZM-01 check.py on the installed V9 desktop.

The original kit supplied a project with a manual connection dialog. This one
opens a personal space. Keep the original page, selectors and Playwright expect.
"""
from contextlib import contextmanager
from playwright.sync_api import expect

active = None


@contextmanager
def session(kit):
    app, page = active
    assert kit == app.parent
    yield page
