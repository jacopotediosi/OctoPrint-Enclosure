from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

from typing_extensions import override

from octoprint_enclosure.utils import N_

from .base import Requirement, UnmetRequirement, always

if TYPE_CHECKING:
    import logging
    from collections.abc import Callable

    from octoprint_enclosure.config import BaseConfig


@dataclass(frozen=True)
class OneWireRequirement(Requirement):
    """1-Wire enabled on the GPIO pin that a configuration uses."""

    get_gpio: Callable[[Any], int]
    """Get the GPIO pin for a configuration."""

    applies: Callable[[Any], bool] = always

    @override
    def check(self, config: BaseConfig, logger: logging.Logger) -> UnmetRequirement | None:
        if not self.applies(config):
            return None

        gpio = self.get_gpio(config)

        if not Path("/sys/bus/w1/devices").exists():
            # 1-Wire on a GPIO pin other than 4 is enabled only by an overlay
            if gpio != 4:
                return UnmetRequirement(
                    N_(
                        "1-Wire is not enabled: add <code>dtoverlay=w1-gpio,gpiopin=%(gpio)s</code> to "
                        "<code>config.txt</code>, and reboot.",
                    ),
                    {"gpio": gpio},
                )

            # raspi-config enables 1-Wire on GPIO 4
            return UnmetRequirement(
                N_(
                    "1-Wire is not enabled: run <code>sudo raspi-config</code>, enable 1-Wire in the interface "
                    "options, and reboot.",
                ),
            )

        # Each 1-Wire overlay adds a node whose gpios are the GPIO controller, the pin and its flags, as big endian
        # 32-bit numbers
        pins = set()
        for node_path in Path("/proc/device-tree").glob("onewire*"):
            try:
                compatible = (node_path / "compatible").read_bytes()
                gpios = (node_path / "gpios").read_bytes()
            except OSError:
                continue
            if b"w1-gpio" in compatible.split(b"\0") and len(gpios) >= 8:
                pins.add(int.from_bytes(gpios[4:8], "big"))

        if pins and gpio not in pins:
            return UnmetRequirement(
                N_(
                    "1-Wire is enabled on GPIO %(enabled_gpios)s, not on GPIO %(gpio)s: add "
                    "<code>dtoverlay=w1-gpio,gpiopin=%(gpio)s</code> to <code>config.txt</code>, and reboot.",
                ),
                {"enabled_gpios": ", ".join(str(pin) for pin in sorted(pins)), "gpio": gpio},
            )

        return None


@dataclass(frozen=True)
class AnalogAudioOffRequirement(Requirement):
    """The analog audio turned off, e.g. when a GPIO pin uses the PWM, which the analog audio also uses."""

    get_gpio: Callable[[Any], int]
    """Get the GPIO pin for a configuration."""

    applies: Callable[[Any], bool] = always

    @override
    def check(self, config: BaseConfig, logger: logging.Logger) -> UnmetRequirement | None:
        if not self.applies(config):
            return None

        gpio = self.get_gpio(config)

        # The audio driver plays on the headphone jack when enable_headphones is Y, or up to kernel 5.15 when
        # enable_compat_alsa is Y. The parameters don't exist while the driver is not loaded.
        for parameter_name in ("enable_headphones", "enable_compat_alsa"):
            try:
                enabled = Path(f"/sys/module/snd_bcm2835/parameters/{parameter_name}").read_text().strip() == "Y"
            except OSError:
                continue
            if enabled:
                return UnmetRequirement(
                    N_(
                        "GPIO %(gpio)s uses the PWM of the analog audio: turn the audio off with "
                        "<code>dtparam=audio=off</code> in <code>config.txt</code>, and reboot.",
                    ),
                    {"gpio": gpio},
                )

        return None
