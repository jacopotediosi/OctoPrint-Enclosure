from __future__ import annotations

from dataclasses import dataclass, field, fields
from typing import TYPE_CHECKING, ClassVar, Optional

from typing_extensions import assert_never

from octoprint_enclosure.outputs import (
    ColorOutput,
    Output,
    OutputError,
    OutputSetState,
    PwmOutput,
    SwitchOutput,
    ThermostatOutput,
)
from octoprint_enclosure.outputs.registry import OUTPUTS
from octoprint_enclosure.permissions import PluginPermission
from octoprint_enclosure.utils import MeasurementType, Rgb, format_hex_color

from .base import BaseApi
from .bodies import UNSET, Body, Percent
from .responses import SettingsItemResponse, error_response, settings_item_response, settings_items_response
from .routes import route

if TYPE_CHECKING:
    from collections.abc import Mapping

    from flask import Response

    from octoprint_enclosure.engine import ControlLoop
    from octoprint_enclosure.outputs import Outputs, Thermostat
    from octoprint_enclosure.outputs.registry import AnyOutput
    from octoprint_enclosure.plugin_context import PluginContext


def _output_types(output_class: type[Output]) -> list[str]:
    return [output_type.value for output_type, registered in OUTPUTS.items() if issubclass(registered, output_class)]


@dataclass(frozen=True)
class OutputResponse(SettingsItemResponse):
    """An output, and its state."""

    on: bool | None
    """Whether the output is on, or null if it can't be read."""

    @classmethod
    def from_output(cls, output: AnyOutput, target: float | None) -> OutputResponse:
        """Describe an output, reading its state.

        Args:
            output (AnyOutput): The output.
            target (float | None): The target of the thermostat of the output, or None if the thermostat is off or
                the output is not a thermostat.

        Returns:
            OutputResponse: The output with its state, as the response of its type.

        """
        config = output.config
        settings_item_fields = {"id": config.index_id, "type": config.output_type.value, "label": config.label}
        on = output.is_on()

        if isinstance(output, SwitchOutput):
            return SwitchOutputResponse(**settings_item_fields, on=on)
        if isinstance(output, PwmOutput):
            return PwmOutputResponse(**settings_item_fields, on=on, duty_cycle=output.duty_cycle)
        if isinstance(output, ColorOutput):
            color = Rgb(0, 0, 0) if output.color is None else output.color
            return ColorOutputResponse(**settings_item_fields, on=on, color=format_hex_color(color))
        if isinstance(output, ThermostatOutput):
            measurement = output.config.temp_ctr_type.measurement_type.value
            return ThermostatOutputResponse(**settings_item_fields, on=on, target=target, measurement=measurement)
        assert_never(output)

    @classmethod
    def from_outputs(cls, outputs: Outputs, thermostats: Mapping[int, Thermostat]) -> list[OutputResponse]:
        """Describe the outputs, reading their state.

        Args:
            outputs (Outputs): The outputs.
            thermostats (Mapping[int, Thermostat]): The thermostats, by the id of their output.

        Returns:
            list[OutputResponse]: The outputs with their state, each as the response of its type.

        """
        responses = []
        for output in outputs.get_all():
            thermostat = thermostats.get(output.config.index_id)
            target = None if thermostat is None else thermostat.target
            responses.append(cls.from_output(output, target))
        return responses


@dataclass(frozen=True)
class SwitchOutputResponse(OutputResponse):
    """An output that is only on or off, like a relay."""

    type: str = field(metadata={"enum": _output_types(SwitchOutput)})


@dataclass(frozen=True)
class PwmOutputResponse(OutputResponse):
    """A PWM output."""

    type: str = field(metadata={"enum": _output_types(PwmOutput)})

    duty_cycle: float = field(metadata={"examples": [40]})
    """The duty cycle, from 0 to 100."""


@dataclass(frozen=True)
class ColorOutputResponse(OutputResponse):
    """An output that shows a color, like a LED strip."""

    type: str = field(metadata={"enum": _output_types(ColorOutput)})

    color: str = field(metadata={"examples": ["#ff8800"]})
    """The color, as "#rrggbb"."""


@dataclass(frozen=True)
class ThermostatOutputResponse(OutputResponse):
    """A thermostat. It is on when its device, like a heater, is on."""

    type: str = field(metadata={"enum": _output_types(ThermostatOutput)})

    target: float | None = field(metadata={"examples": [30]})
    """The target temperature in Celsius, or the target relative humidity in percent, or null if the thermostat is
    off."""

    measurement: str = field(metadata={"enum": [measurement.value for measurement in MeasurementType]})
    """What the thermostat keeps at its target: "temperature" or "humidity"."""


@dataclass(frozen=True)
class OutputBody(Body):
    """What to change in an output, with exactly one attribute."""

    exactly_one_attribute = True

    examples: ClassVar[dict] = {
        "Turn a relay on": {"on": True},
        "Turn any output off": {"on": False},
        "Set the duty cycle of a PWM output": {"duty_cycle": 40},
        "Set the color of a LED strip": {"color": "#ff8800"},
        "Set the target of a thermostat": {"target": 30},
        "Turn a thermostat off": {"target": None},
    }

    on: bool = UNSET
    """Whether the output is on. False turns any output off, true turns on only an output that is only on or off."""

    duty_cycle: Percent = UNSET
    """The duty cycle of a PWM output, from 0 to 100."""

    color: Rgb = UNSET
    """The color of an output that shows a color, as "#rrggbb"."""

    target: Optional[float] = UNSET  # noqa: UP045 - Body.from_json evaluates, and float | None fails on Python < 3.10
    """The target of a thermostat, as a temperature in Celsius or a relative humidity in percent, or null to turn
    the thermostat off."""


class OutputsApi(BaseApi):
    """The HTTP API of the outputs."""

    _outputs: Outputs
    _control_loop: ControlLoop

    def __init__(self, plugin_context: PluginContext) -> None:
        """Create the API.

        Args:
            plugin_context (PluginContext): The plugin context.

        """
        super().__init__(plugin_context)
        self._outputs = plugin_context.outputs
        self._control_loop = plugin_context.control_loop

    @route("GET", "/outputs", permission=PluginPermission.STATUS, responses={200: [OutputResponse]})
    def get_outputs(self) -> Response:
        """List the outputs, ordered by id, with their state."""
        thermostats = self._control_loop.get_thermostats()
        return settings_items_response(OutputResponse.from_outputs(self._outputs, thermostats))

    @route(
        "GET",
        "/outputs/<int:output_id>",
        permission=PluginPermission.STATUS,
        responses={200: OutputResponse},
        errors={404: "No output has that id."},
    )
    def get_output(self, output_id: int) -> Response:
        """Get an output, with its state."""
        try:
            return settings_item_response(self._get_output_response(self._outputs.get(output_id)))
        except OutputError:
            return error_response(404, f"No output has id {output_id}.")

    @route(
        "PATCH",
        "/outputs/<int:output_id>",
        permission=PluginPermission.OUTPUTS_CONTROL,
        body=OutputBody,
        responses={200: OutputResponse},
        errors={
            404: "No output has that id.",
            422: "The body is not a JSON object, or its attributes are unknown, missing, not valid, or not valid for "
            "the type of the output.",
        },
    )
    def set_output(self, output_id: int, body: OutputBody) -> Response:
        """Control an output.

        The attribute to send depends on the type of the output:

        - `on`: false turns any output off; true turns on only an output that is only on or off.
        - `duty_cycle`: for a PWM output.
        - `color`: for an output that shows a color.
        - `target`: for a thermostat; null turns it off.
        """  # noqa: DOC201 - the OpenAPI documentation is built from this docstring
        try:
            output = self._outputs.get(output_id)
        except OutputError:
            return error_response(404, f"No output has id {output_id}.")

        attribute = next(field.name for field in fields(body) if getattr(body, field.name) is not UNSET)
        value = getattr(body, attribute)
        setpoint_class = output.setpoint_class
        setpoint_fields = {field.name for field in fields(setpoint_class)}

        if (attribute == "on" and value is False) or (attribute in setpoint_fields and value is None):
            set_state, setpoint = OutputSetState.OFF, None
        elif attribute == "on" and not setpoint_fields:
            set_state, setpoint = OutputSetState.ON, setpoint_class()
        elif attribute in setpoint_fields:
            set_state, setpoint = OutputSetState.ON, setpoint_class(**{attribute: value})
        else:
            problem = "can only be false" if attribute == "on" else "is not valid"
            output_type = output.config.output_type.value
            return error_response(
                422,
                f"Invalid attributes: '{attribute}' {problem} for an output of type {output_type}.",
            )

        self._control_loop.control_output(output_id, set_state, setpoint, origin="API", wait=True)

        return settings_item_response(self._get_output_response(output))

    def _get_output_response(self, output: AnyOutput) -> OutputResponse:
        thermostat = self._control_loop.get_thermostats().get(output.config.index_id)
        target = None if thermostat is None else thermostat.target
        return OutputResponse.from_output(output, target)
