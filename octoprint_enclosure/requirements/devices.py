from __future__ import annotations

import math
import os
import stat
from abc import abstractmethod
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any, ClassVar

from typing_extensions import override

from octoprint_enclosure.utils import N_, get_user_name

from .base import Requirement, UnmetRequirement, always

try:
    import grp
except ImportError:  # grp exists only on Unix
    grp = None

if TYPE_CHECKING:
    import logging
    from collections.abc import Callable

    from octoprint_enclosure.config import BaseConfig


class DeviceRequirement(Requirement):
    """A device file that OctoPrint must be able to read and write."""

    @abstractmethod
    def _get_device_path(self, config: BaseConfig) -> str:
        """Get the path of the device for a configuration.

        Args:
            config (BaseConfig): The configuration of the settings item.

        Returns:
            str: The path of the device.

        """

    @abstractmethod
    def _get_unmet_when_missing(self, config: BaseConfig) -> UnmetRequirement:
        """Get the unmet requirement for a configuration whose device doesn't exist.

        Args:
            config (BaseConfig): The configuration of the settings item.

        Returns:
            UnmetRequirement: The unmet requirement.

        """

    @override
    def check(self, config: BaseConfig, logger: logging.Logger) -> UnmetRequirement | None:
        # The requirement doesn't apply to the configuration
        if not self.applies(config):
            return None

        # Get the path of the device
        device_path = self._get_device_path(config)

        # The device doesn't exist
        if not Path(device_path).exists():
            return self._get_unmet_when_missing(config)

        # The device exists, but OctoPrint can't read and write it
        if not os.access(device_path, os.R_OK | os.W_OK):
            # Find the user OctoPrint runs as and the group of the device
            octoprint_user = get_user_name()
            device_status = Path(device_path).stat()
            try:
                device_group = grp.getgrgid(device_status.st_gid) if grp is not None else None
            except KeyError:
                device_group = None

            # Generic message: the device group is unknown or root, or it can't read and write the device,
            # or OctoPrint runs as root or already has the device group, so something else stops it
            group_permissions = stat.S_IRGRP | stat.S_IWGRP
            if (
                device_group is None
                or device_group.gr_gid == 0
                or device_status.st_mode & group_permissions != group_permissions
                or os.geteuid() == 0
                or device_status.st_gid == os.getegid()
                or device_status.st_gid in os.getgroups()
            ):
                return UnmetRequirement(
                    N_(
                        "OctoPrint can't open <code>%(device)s</code>: give the user <code>%(user)s</code> "
                        "access to it.",
                    ),
                    {"device": device_path, "user": octoprint_user},
                )

            # The OctoPrint user is in the device group, but OctoPrint doesn't have the group until it restarts
            values = {"device": device_path, "user": octoprint_user, "group": device_group.gr_name}
            if octoprint_user in device_group.gr_mem:
                return UnmetRequirement(
                    N_(
                        "OctoPrint can't open <code>%(device)s</code> yet: restart OctoPrint or reboot, so that it "
                        "runs with the group <code>%(group)s</code> of the user <code>%(user)s</code>.",
                    ),
                    values,
                )

            # The OctoPrint user is not in the device group
            return UnmetRequirement(
                N_(
                    "OctoPrint can't open <code>%(device)s</code>: add the user <code>%(user)s</code> to the group "
                    "<code>%(group)s</code> with <code>sudo usermod -aG %(group)s %(user)s</code>, then "
                    "restart OctoPrint or reboot.",
                ),
                values,
            )

        # The device exists and OctoPrint can read and write it
        return None


@dataclass(frozen=True)
class I2cBusRequirement(DeviceRequirement):
    """An I2C bus that OctoPrint can use, optionally with an address that no kernel driver uses and a highest speed."""

    get_bus: Callable[[Any], int]
    """Get the number of the bus for a configuration."""

    get_address: Callable[[Any], int] | None = None
    """Get the address for a configuration, which no kernel driver must use, since a driver makes the address busy for
    OctoPrint. None if the address is not checked."""

    max_speed_hz: int | None = None
    """The highest speed allowed for the bus, or None if the speed is not checked."""

    applies: Callable[[Any], bool] = always

    @override
    def check(self, config: BaseConfig, logger: logging.Logger) -> UnmetRequirement | None:
        if not self.applies(config):
            return None

        # The bus doesn't exist, or OctoPrint can't open it
        device_unmet = super().check(config, logger)
        if device_unmet is not None:
            return device_unmet

        bus = self.get_bus(config)

        # A kernel driver uses the address, which makes it busy for OctoPrint
        if self.get_address is not None:
            address = self.get_address(config)
            driver_path = Path(f"/sys/bus/i2c/devices/{bus}-{address:04x}/driver")
            if driver_path.exists():
                return UnmetRequirement(
                    N_(
                        "The address <code>0x%(address)s</code> of the I2C bus %(bus)s is used by the kernel driver "
                        "<code>%(driver)s</code>: remove its overlay from <code>config.txt</code>, and reboot.",
                    ),
                    {"address": f"{address:02x}", "bus": bus, "driver": driver_path.resolve().name},
                )

        # The device tree holds the speed of a hardware bus as a big endian 32-bit number
        device_tree_path = Path(f"/sys/bus/i2c/devices/i2c-{bus}/of_node")
        try:
            speed_hz = int.from_bytes((device_tree_path / "clock-frequency").read_bytes()[:4], "big")
            made_with_i2c_gpio = False
        except OSError:
            # A bus made with i2c-gpio holds instead its delay, by default 2 microseconds, which gives about 100 kHz.
            # Its clock period is at least twice the delay, and the driver uses its own default for a delay of 0.
            try:
                i2c_gpio_delay_us = int.from_bytes((device_tree_path / "i2c-gpio,delay-us").read_bytes()[:4], "big")
            except OSError:
                i2c_gpio_delay_us = 2
            speed_hz = min(100_000, 500_000 // i2c_gpio_delay_us) if i2c_gpio_delay_us > 0 else 100_000
            made_with_i2c_gpio = True

        if self.max_speed_hz is not None and speed_hz > self.max_speed_hz:
            # A bus made with i2c-gpio sets its speed with i2c_gpio_delay_us
            if made_with_i2c_gpio:
                message_template = N_(
                    "This needs the I2C bus %(bus)s at %(max_speed_khz)s kHz at most, but it runs at about "
                    "%(speed_khz)s kHz: "
                    "add <code>i2c_gpio_delay_us=%(i2c_gpio_delay_us)s</code> to the overlay of the bus in "
                    "<code>config.txt</code>, and reboot.",
                )
            # A bus other than 1 is made by an overlay, which sets its speed with baudrate
            elif bus != 1:
                message_template = N_(
                    "This needs the I2C bus %(bus)s at %(max_speed_khz)s kHz at most, but it runs at "
                    "%(speed_khz)s kHz: add <code>baudrate=%(max_speed_hz)s</code> to the overlay of the bus in "
                    "<code>config.txt</code>, e.g. <code>dtoverlay=i2c3,baudrate=%(max_speed_hz)s</code>, and reboot.",
                )
            # Bus 1 is the ARM I2C bus, whose speed dtparam=i2c_arm_baudrate sets
            else:
                message_template = N_(
                    "This needs the I2C bus %(bus)s at %(max_speed_khz)s kHz at most, but it runs at "
                    "%(speed_khz)s kHz: set <code>dtparam=i2c_arm_baudrate=%(max_speed_hz)s</code> in "
                    "<code>config.txt</code>, and reboot.",
                )

            return UnmetRequirement(
                message_template,
                {
                    "bus": bus,
                    "i2c_gpio_delay_us": math.ceil(500_000 / self.max_speed_hz),
                    "max_speed_hz": self.max_speed_hz,
                    "max_speed_khz": self.max_speed_hz // 1000,
                    "speed_khz": speed_hz // 1000,
                },
            )

        return None

    @override
    def _get_device_path(self, config: BaseConfig) -> str:
        return f"/dev/i2c-{self.get_bus(config)}"

    @override
    def _get_unmet_when_missing(self, config: BaseConfig) -> UnmetRequirement:
        bus = self.get_bus(config)

        if bus != 1 and not Path(f"/sys/bus/i2c/devices/i2c-{bus}").is_dir():
            return UnmetRequirement(
                N_(
                    "The I2C bus %(bus)s doesn't exist: add the overlay that makes it to <code>config.txt</code>, "
                    "e.g. <code>dtoverlay=i2c-gpio,bus=%(bus)s</code>, and reboot.",
                ),
                {"bus": bus},
            )

        return UnmetRequirement(
            N_("I2C is not enabled: run <code>sudo raspi-config</code> and enable I2C in the interface options."),
        )


@dataclass(frozen=True)
class SpiDeviceRequirement(DeviceRequirement):
    """A chip select of an SPI bus that OctoPrint can use, optionally with a big enough buffer of the SPI driver."""

    get_bus_and_chip_select: Callable[[Any], tuple[int, int]]
    """Get the number of the bus and the chip select for a configuration, e.g. (0, 1) for CE1 of the bus 0."""

    get_transfer_bytes: Callable[[Any], int] | None = None
    """Get the bytes of the longest SPI transfer for a configuration. None if the buffer is not checked."""

    applies: Callable[[Any], bool] = always

    @override
    def check(self, config: BaseConfig, logger: logging.Logger) -> UnmetRequirement | None:
        if not self.applies(config):
            return None

        # The chip select doesn't exist, or OctoPrint can't open it
        device_unmet = super().check(config, logger)
        if device_unmet is not None:
            return device_unmet

        if self.get_transfer_bytes is not None:
            # The driver has a buffer of 4096 bytes, unless its bufsiz parameter sets another size
            try:
                buffer_bytes = int(Path("/sys/module/spidev/parameters/bufsiz").read_text())
            except (OSError, ValueError):
                buffer_bytes = 4096

            # The driver rounds the transfer up to a multiple of the DMA alignment before comparing it with its buffer.
            # The largest DMA alignment of the Raspberry Pi kernels is 128 bytes (ARCH_DMA_MINALIGN on arm64).
            needed_bytes = math.ceil(self.get_transfer_bytes(config) / 128) * 128
            if needed_bytes > buffer_bytes:
                return UnmetRequirement(
                    N_(
                        "This needs an SPI buffer of %(needed)s bytes, but the buffer has %(size)s: add "
                        "<code>spidev.bufsiz=%(needed)s</code> to the line in <code>cmdline.txt</code>, and reboot.",
                    ),
                    {"needed": needed_bytes, "size": buffer_bytes},
                )

        return None

    @override
    def _get_device_path(self, config: BaseConfig) -> str:
        bus, chip_select = self.get_bus_and_chip_select(config)
        return f"/dev/spidev{bus}.{chip_select}"

    @override
    def _get_unmet_when_missing(self, config: BaseConfig) -> UnmetRequirement:
        bus, chip_select = self.get_bus_and_chip_select(config)

        if not Path(f"/sys/class/spi_master/spi{bus}").is_dir():
            # A bus other than 0 exists only if an overlay makes it
            if bus != 0:
                return UnmetRequirement(
                    N_(
                        "The SPI bus %(bus)s doesn't exist: add the overlay that makes it to "
                        "<code>config.txt</code>, e.g. <code>dtoverlay=spi%(bus)s-2cs</code>, and reboot.",
                    ),
                    {"bus": bus},
                )

            # Bus 0 exists once SPI is enabled
            return UnmetRequirement(
                N_(
                    "SPI is not enabled: run <code>sudo raspi-config</code> and enable SPI in the interface options.",
                ),
            )

        # The chip select has a device, but its overlay gives it to another driver
        if Path(f"/sys/bus/spi/devices/spi{bus}.{chip_select}").exists():
            return UnmetRequirement(
                N_(
                    "The chip select CE%(chip_select)s of the SPI bus %(bus)s is given to another driver: remove its "
                    "overlay from <code>config.txt</code>, and reboot.",
                ),
                {"chip_select": chip_select, "bus": bus},
            )

        # The overlay of the bus doesn't make the chip select
        return UnmetRequirement(
            N_(
                "The SPI bus %(bus)s has no chip select CE%(chip_select)s: use an overlay that makes it in "
                "<code>config.txt</code>, e.g. <code>dtoverlay=spi%(bus)s-2cs</code>, and reboot.",
            ),
            {"bus": bus, "chip_select": chip_select},
        )


@dataclass(frozen=True)
class GpioMemoryRequirement(DeviceRequirement):
    """Access to the GPIO pins through `/dev/gpiomem`, which RPi.GPIO and rpi_ws281x use."""

    _DEVICE_PATH: ClassVar[str] = "/dev/gpiomem"

    applies: Callable[[Any], bool] = always

    @override
    def _get_device_path(self, config: BaseConfig) -> str:
        return self._DEVICE_PATH

    @override
    def _get_unmet_when_missing(self, config: BaseConfig) -> UnmetRequirement:
        return UnmetRequirement(
            N_("This system has no <code>%(device)s</code>: its GPIO pins can't be used."),
            {"device": self._DEVICE_PATH},
        )


@dataclass(frozen=True)
class GpioChipRequirement(DeviceRequirement):
    """Access to the GPIO pins through `/dev/gpiochip0`, which libgpiod uses."""

    _DEVICE_PATH: ClassVar[str] = "/dev/gpiochip0"

    applies: Callable[[Any], bool] = always

    @override
    def _get_device_path(self, config: BaseConfig) -> str:
        return self._DEVICE_PATH

    @override
    def _get_unmet_when_missing(self, config: BaseConfig) -> UnmetRequirement:
        return UnmetRequirement(
            N_("This system has no <code>%(device)s</code>: its GPIO pins can't be used."),
            {"device": self._DEVICE_PATH},
        )
