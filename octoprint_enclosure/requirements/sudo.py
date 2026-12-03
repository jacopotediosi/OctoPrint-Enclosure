from __future__ import annotations

import os
import subprocess
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from typing_extensions import override

from octoprint_enclosure.utils import N_, get_user_name

from .base import Requirement, UnmetRequirement, always

if TYPE_CHECKING:
    import logging
    from collections.abc import Callable, Sequence

    from octoprint_enclosure.config import BaseConfig

SUDO_TIMEOUT_SECONDS = 5


@dataclass(frozen=True)
class SudoRequirement(Requirement):
    """A command that OctoPrint can run as root with sudo, without a password."""

    command: Sequence[str]
    """The command to run with sudo to check the requirement."""

    applies: Callable[[Any], bool] = always

    @override
    def check(self, config: BaseConfig, logger: logging.Logger) -> UnmetRequirement | None:
        if not self.applies(config) or os.geteuid() == 0:
            return None

        try:
            result = subprocess.run(  # noqa: S603 - the command comes from the code
                ["sudo", "-n", *self.command],  # noqa: S607 - the command comes from the code
                capture_output=True,
                encoding="utf-8",
                errors="replace",
                timeout=SUDO_TIMEOUT_SECONDS,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired) as error:
            can_sudo = False
            reason = str(error)
        else:
            can_sudo = result.returncode == 0
            reason = result.stderr.strip() or f"exit code {result.returncode}"

        logger.debug(
            "Checked whether sudo runs %s without a password: %s",
            " ".join(self.command),
            "yes" if can_sudo else f"no, {reason}",
        )

        if not can_sudo:
            return UnmetRequirement(
                N_(
                    "This needs root: let the user <code>%(user)s</code> run <code>sudo</code> without a password, "
                    "e.g. with the line <code>%(user)s ALL=(ALL) NOPASSWD: ALL</code> in a file made with "
                    "<code>sudo visudo -f /etc/sudoers.d/octoprint-enclosure</code>.",
                ),
                {"user": get_user_name()},
            )

        return None
