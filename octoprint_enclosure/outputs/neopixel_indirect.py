from __future__ import annotations

from dataclasses import dataclass

from typing_extensions import override

from octoprint_enclosure.config import HexInt, config_field
from octoprint_enclosure.requirements import I2cBusRequirement
from octoprint_enclosure.utils import N_

from .color import ColorOutput
from .config import OutputConfig

BUS = 1


@dataclass(frozen=True)
class NeopixelIndirectConfig(OutputConfig):
    """The configuration of NeoPixels driven by a microcontroller on the I2C bus."""

    help_text = N_(
        "Connect a 5V microcontroller, e.g. an Arduino Uno, to the I2C bus through a level shifter. Then, in the "
        "Arduino IDE, install the Adafruit NeoPixel library and upload "
        "<code>extras/octoprint_neopixel/octoprint_neopixel.ino</code> to the microcontroller.",
    )

    requirements = (
        I2cBusRequirement(get_bus=lambda _config: BUS, get_address=lambda config: config.microcontroller_address),
    )

    microcontroller_address: HexInt = config_field(
        label=N_("Microcontroller Address"),
        help_text=N_(
            "Address of the microcontroller, in hexadecimal. Find it by running <code>i2cdetect -y -a 1</code>, after "
            "installing it with <code>sudo apt install i2c-tools</code>.",
        ),
        min_value=0,
        max_value=127,
    )
    """The I2C address of the microcontroller."""

    gpio_pin: int = config_field(
        label=N_("Microcontroller Pin"),
        help_text=N_("Pin of the microcontroller the NeoPixels are connected to."),
        min_value=0,
        max_value=255,
    )
    """The pin of the microcontroller the NeoPixels are connected to."""

    neopixel_count: int = config_field(
        label=N_("Number of LEDs"),
        help_text=N_("Number of LEDs on the strip."),
        min_value=1,
        max_value=255,
    )
    """The number of NeoPixels."""

    neopixel_brightness: int = config_field(
        default=255,
        label=N_("Brightness"),
        help_text=N_("Value between 0 and 255."),
        min_value=0,
        max_value=255,
    )
    """The brightness of the NeoPixels, from 0 to 255."""


class NeopixelIndirectOutput(ColorOutput[NeopixelIndirectConfig]):
    """NeoPixels driven by a microcontroller on the I2C bus."""

    config_class = NeopixelIndirectConfig

    @override
    def _write_color(self, red: int, green: int, blue: int) -> None:
        config = self.config

        # The microcontroller reads pin, count, brightness, red, green and blue from register 0
        data = [config.gpio_pin, config.neopixel_count, config.neopixel_brightness, red, green, blue]
        self._logger.debug("Writing %s to I2C address %s", data, config.microcontroller_address)
        with self._i2c.SMBus(BUS) as bus:
            bus.write_i2c_block_data(config.microcontroller_address, 0, data)
