"""Stable identifiers shared by browser-engine configuration and account grants."""
import re

APP_ID = re.compile(r"[a-z][a-z0-9-]{0,47}")
LOCAL_IDS = frozenset(("symonchat", "ravencalc"))
