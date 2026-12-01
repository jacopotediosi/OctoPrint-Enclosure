from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from typing_extensions import override

from .base import Output
from .setpoint import Setpoint
from .switch import Switch, SwitchConfig

if TYPE_CHECKING:
    import logging

    from octoprint_enclosure.hardware import GpioBackend, I2cBackend


@dataclass(frozen=True)
class SwitchOutputConfig(SwitchConfig):
    """The configuration of a switch output."""


@dataclass(frozen=True)
class SwitchSetpoint(Setpoint):
    """The setpoint a switch output is turned on to."""


class SwitchOutput(Output[SwitchOutputConfig, SwitchSetpoint]):
    """An output that is either on or off, on a GPIO pin or driven by a device on the I2C bus."""

    config_class = SwitchOutputConfig
    setpoint_class = SwitchSetpoint

    _switch: Switch
    """The switch of the output."""

    def __init__(self, config: SwitchOutputConfig, gpio: GpioBackend, i2c: I2cBackend, logger: logging.Logger) -> None:
        """Create the output.

        Args:
            config (SwitchOutputConfig): The configuration of the output.
            gpio (GpioBackend): The GPIO backend.
            i2c (I2cBackend): The I2C backend.
            logger (logging.Logger): The logger to write to.

        """
        super().__init__(config, gpio, i2c, logger)
        self._switch = Switch(config, gpio, i2c, logger)

    @property
    @override
    def claimed_pins(self) -> frozenset[int]:
        return self._switch.claimed_pins

    @override
    def setup(self) -> None:
        self._switch.setup()

    @override
    def _is_on(self) -> bool:
        return self._switch.is_on()

    def turn_on(self, setpoint: SwitchSetpoint) -> None:  # noqa: ARG002 - every output is turned on with a setpoint
        """Turn the output on.

        Args:
            setpoint (SwitchSetpoint): Nothing: the output is just on.

        Raises:
            Exception: If the output switch can't be written.

        """
        self._switch.set(on=True)

    @override
    def turn_off(self) -> None:
        self._switch.set(on=False)
