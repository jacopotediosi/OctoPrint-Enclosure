from __future__ import annotations

import os

try:
    import pwd
except ImportError:  # pwd exists only on Unix
    pwd = None


def get_user_name() -> str:
    """Get the name of the user OctoPrint runs as.

    Returns:
        str: The name of the user or its id if it has no name.

    """
    if pwd is None:
        return ""

    user_id = os.geteuid()
    try:
        return pwd.getpwuid(user_id).pw_name
    except KeyError:
        return str(user_id)
