from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    import logging
    from collections.abc import Callable, Mapping

    from octoprint_enclosure.config import BaseConfig


@dataclass(frozen=True)
class UnmetRequirement:
    """A requirement that the system doesn't meet, with what to do to meet it."""

    message_template: str
    """What is missing and what to do, in HTML. Can contain `%(name)s` placeholders for translation purposes."""

    message_values: Mapping[str, object] = field(default_factory=dict)
    """The values of the placeholders of the message template, by name."""


class Requirement(ABC):
    """Something the system must provide for a settings item to work, e.g. an enabled I2C bus."""

    applies: Callable[[Any], bool]
    """Tell whether the requirement applies to a configuration."""

    @abstractmethod
    def check(self, config: BaseConfig, logger: logging.Logger) -> UnmetRequirement | None:
        """Check the requirement for a settings item.

        Args:
            config (BaseConfig): The configuration of the settings item.
            logger (logging.Logger): The logger to write to.

        Returns:
            UnmetRequirement | None: The unmet requirement, or None if the system meets it.

        """


def always(_config: object) -> bool:
    """Tell that a requirement always applies.

    Args:
        _config (object): The configuration of the settings item.

    Returns:
        bool: Always True.

    """
    return True
