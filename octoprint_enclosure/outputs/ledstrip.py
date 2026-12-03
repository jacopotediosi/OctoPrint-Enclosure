"""Open-Smart RGB LED Strip driver for the Raspberry Pi.

The protocol comes from Open-Smart-RGB-LED-Strip-Driver-for-Raspberry-Pi by Tim Richardson
(https://github.com/GeekyTim/Open-Smart-RGB-LED-Strip-Driver-for-Raspberry-Pi),
released under the GNU General Public License v3.0,
in turn based on Catalex-Led-Strip-Driver-Raspberry-Pi by Philip Leder
(https://github.com/schlank/Catalex-Led-Strip-Driver-Raspberry-Pi).
"""

from __future__ import annotations

from dataclasses import dataclass

from typing_extensions import override

from octoprint_enclosure.config import config_field
from octoprint_enclosure.requirements import GpioMemoryRequirement
from octoprint_enclosure.utils import N_

from .color import ColorOutput
from .config import OutputConfig

FRAME_BITS = 32


@dataclass(frozen=True)
class LedstripConfig(OutputConfig):
    """The configuration of an Open-Smart RGB LED strip."""

    help_text = N_("Power VCC of the driver from 5V, and the 12V RGB strip from a 12V supply on its +12V terminal.")

    requirements = (GpioMemoryRequirement(),)

    ledstrip_gpio_clk: int = config_field(
        label=N_("CLK GPIO"),
        help_text=N_("GPIO of the clock line (the GPIO number, not the physical pin)."),
        min_value=0,
    )
    """The GPIO pin of the clock signal (CLK)."""

    ledstrip_gpio_dat: int = config_field(
        label=N_("DAT GPIO"),
        help_text=N_("GPIO of the data line (the GPIO number, not the physical pin)."),
        min_value=0,
    )
    """The GPIO pin of the data signal (DAT)."""


class LedstripOutput(ColorOutput[LedstripConfig]):
    """An Open-Smart RGB LED strip output."""

    config_class = LedstripConfig

    @property
    @override
    def claimed_pins(self) -> frozenset[int]:
        return frozenset({self.config.ledstrip_gpio_clk, self.config.ledstrip_gpio_dat})

    @override
    def _write_color(self, red: int, green: int, blue: int) -> None:
        self._gpio.setup(self.config.ledstrip_gpio_clk, self._gpio.OUT)
        self._gpio.setup(self.config.ledstrip_gpio_dat, self._gpio.OUT)

        # Two flag bits at 1, the check bits of the color components, then blue, green and red
        frame = 0b11 << 30
        frame |= self._get_check_bits(blue)
        frame |= self._get_check_bits(green)
        frame |= self._get_check_bits(red)
        frame |= blue << 16
        frame |= green << 8
        frame |= red

        # The frame goes between two frames of zeros
        self._send_bits(0, FRAME_BITS)
        self._send_bits(frame, FRAME_BITS)
        self._send_bits(0, FRAME_BITS)

    @staticmethod
    def _get_check_bits(component: int) -> int:
        # The complement of bits 7 and 6 of the component
        check_bits = 0
        if component & 0x80 == 0:
            check_bits |= 0b10
        if component & 0x40 == 0:
            check_bits |= 0b01
        return check_bits

    def _send_bits(self, value: int, count: int) -> None:
        # The most significant bit first, with a clock pulse after each one
        for bit in reversed(range(count)):
            self._gpio.output(self.config.ledstrip_gpio_dat, bool((value >> bit) & 1))
            self._gpio.output(self.config.ledstrip_gpio_clk, self._gpio.LOW)
            self._gpio.output(self.config.ledstrip_gpio_clk, self._gpio.HIGH)
