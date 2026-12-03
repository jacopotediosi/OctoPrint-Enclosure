from __future__ import annotations

import os
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from typing_extensions import override

from octoprint_enclosure.config import config_field
from octoprint_enclosure.requirements import (
    AnalogAudioOffRequirement,
    GpioMemoryRequirement,
    SpiDeviceRequirement,
    SudoRequirement,
)
from octoprint_enclosure.utils import N_, LabeledValue

from .color import ColorOutput
from .config import OutputConfig

# Worker configs
WORKER_PATH = Path(__file__).with_name("neopixel_direct_worker.py")
WORKER_TIMEOUT_SECONDS = 3
WORKER_TERMINATE_TIMEOUT_SECONDS = 2

# SPI (no root)
SPI_PIN = 10
SPI_BUS = 0
SPI_CHIP_SELECT = 0

# rpi_ws281x sends 4 colors of 8 bits per LED, each bit as 3 SPI bits, then 55 us of reset (PCM_BYTE_COUNT in ws2811.c)
SPI_BITS_PER_LED = 4 * 8 * 3
SPI_RESET_BITS = 132

# PWM (needs root)
PWM_PINS = frozenset({12, 13, 18, 19})

# PCM (needs root)
PCM_PIN = 21

# DMA (used only by PWM or PCM)
DEFAULT_DMA_CHANNEL = 10


def _uses_spi(config: NeopixelDirectConfig) -> bool:
    return config.gpio_pin == SPI_PIN


def _uses_pwm(config: NeopixelDirectConfig) -> bool:
    return config.gpio_pin in PWM_PINS


def _uses_pcm(config: NeopixelDirectConfig) -> bool:
    return config.gpio_pin == PCM_PIN


def _spi_transfer_bytes(config: NeopixelDirectConfig) -> int:
    # Like PCM_BYTE_COUNT in ws2811.c: the bits of the LEDs and of the reset, in bytes, rounded down to a multiple of
    # 8 bytes, plus 8 bytes of padding
    bits = config.neopixel_count * SPI_BITS_PER_LED + SPI_RESET_BITS
    return bits // 8 // 8 * 8 + 8


@dataclass(frozen=True)
class NeopixelDirectConfig(OutputConfig):
    """The configuration of NeoPixels connected directly to the Raspberry Pi."""

    help_text = N_(
        "The data line needs a level shifter from 3.3V to 5V, and the LEDs a 5V supply of their own, with a common "
        "ground.",
    )

    requirements = (
        SpiDeviceRequirement(
            get_bus_and_chip_select=lambda _config: (SPI_BUS, SPI_CHIP_SELECT),
            get_transfer_bytes=_spi_transfer_bytes,
            applies=_uses_spi,
        ),
        GpioMemoryRequirement(applies=_uses_spi),
        SudoRequirement(
            command=(sys.executable, str(WORKER_PATH), "--check"),
            applies=lambda config: _uses_pwm(config) or _uses_pcm(config),
        ),
        AnalogAudioOffRequirement(get_gpio=lambda config: config.gpio_pin, applies=_uses_pwm),
    )

    gpio_pin: int = config_field(
        label=N_("GPIO"),
        help_text=N_(
            "GPIO numbers, not physical pins. Prefer GPIO 10. On GPIO 10, the NeoPixels must be the only device on "
            "the SPI bus 0; set <code>core_freq=250</code> (Pi 3, Zero 2 W) or <code>core_freq=500</code> and "
            "<code>core_freq_min=500</code> (Pi 4) in <code>config.txt</code>. GPIO 21 doesn't work together with I2S "
            "audio devices, e.g. audio HATs.",
        ),
        choices=[
            LabeledValue(value=10, label=N_("GPIO 10 (SPI, no root)")),
            LabeledValue(value=12, label=N_("GPIO 12 (PWM, needs root)")),
            LabeledValue(value=13, label=N_("GPIO 13 (PWM, needs root)")),
            LabeledValue(value=18, label=N_("GPIO 18 (PWM, needs root)")),
            LabeledValue(value=19, label=N_("GPIO 19 (PWM, needs root)")),
            LabeledValue(value=21, label=N_("GPIO 21 (PCM, needs root)")),
        ],
        in_summary=True,
    )
    """The GPIO pin the NeoPixels are connected to."""

    neopixel_count: int = config_field(
        label=N_("Number of LEDs"),
        help_text=N_("Number of LEDs on the strip."),
        min_value=1,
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

    neopixel_dma: Optional[int] = config_field(  # noqa: UP045 - BaseConfig.from_settings evaluates, and int | None fails on Python < 3.10
        default=DEFAULT_DMA_CHANNEL,
        label=N_("DMA Channel"),
        help_text=N_("Leave 10 unless another program uses that channel."),
        min_value=0,
        max_value=15,
        visible_if={"gpio_pin": sorted(PWM_PINS | {PCM_PIN})},
    )
    """The DMA channel used to drive the NeoPixels, or None if not needed (e.g., when using SPI)."""


class NeopixelDirectOutput(ColorOutput[NeopixelDirectConfig]):
    """NeoPixels connected directly to a GPIO pin of the Raspberry Pi."""

    config_class = NeopixelDirectConfig

    @property
    @override
    def claimed_pins(self) -> frozenset[int]:
        return frozenset({self.config.gpio_pin})

    @override
    def setup(self) -> None:
        """Set up the pin of the neopixel direct output."""
        # Free the pin in the GPIO backend, so that the worker can drive it
        self._gpio.cleanup(self.config.gpio_pin)

    @override
    def _write_color(self, red: int, green: int, blue: int) -> None:
        config = self.config

        command = [
            sys.executable,
            str(WORKER_PATH),
            str(config.gpio_pin),
            str(config.neopixel_count),
            str(config.neopixel_brightness),
            str(red),
            str(green),
            str(blue),
            str(config.neopixel_dma if config.neopixel_dma is not None else DEFAULT_DMA_CHANNEL),
        ]

        # rpi_ws281x requires root, except on the pin it drives through SPI
        if os.geteuid() != 0 and config.gpio_pin != SPI_PIN:
            command = ["sudo", "-n", *command]

        self._logger.debug("Running the NeoPixel worker: %s", command)
        with subprocess.Popen(  # noqa: S603 - no shell, and every value from the settings is an integer
            command,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            encoding="utf-8",
            errors="replace",
        ) as process:
            try:
                _, stderr = process.communicate(timeout=WORKER_TIMEOUT_SECONDS)
            except subprocess.TimeoutExpired:
                process.terminate()
                try:
                    process.wait(timeout=WORKER_TERMINATE_TIMEOUT_SECONDS)
                except subprocess.TimeoutExpired:
                    process.kill()
                msg = f"The NeoPixel worker didn't end within {WORKER_TIMEOUT_SECONDS} s"
                raise RuntimeError(msg) from None

        if process.returncode != 0:
            msg = f"The NeoPixel worker exited with code {process.returncode}: {stderr.strip()}"
            raise RuntimeError(msg)
