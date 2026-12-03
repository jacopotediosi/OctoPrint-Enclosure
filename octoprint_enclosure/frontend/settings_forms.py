from __future__ import annotations

from dataclasses import fields
from typing import TYPE_CHECKING, Any, get_type_hints

from octoprint_enclosure.actions.base import ActionConfig
from octoprint_enclosure.actions.registry import ACTIONS
from octoprint_enclosure.automations.base import AutomationConfig
from octoprint_enclosure.automations.registry import AUTOMATIONS
from octoprint_enclosure.config import WIDGET_TYPES, OutputId
from octoprint_enclosure.inputs.config import InputConfig
from octoprint_enclosure.inputs.registry import INPUTS
from octoprint_enclosure.inputs.sensors.registry import SENSORS
from octoprint_enclosure.outputs import ThermostatDeviceType, ThermostatSetpoint
from octoprint_enclosure.outputs.config import OutputConfig
from octoprint_enclosure.outputs.registry import OUTPUTS
from octoprint_enclosure.utils import MeasurementType, TemperatureUnit

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping

    from octoprint_enclosure.config import BaseConfig


_DEVICE_TYPES_BY_MEASUREMENT_TYPE = {
    measurement_type.value: [
        device_type.value for device_type in ThermostatDeviceType if device_type.measurement_type is measurement_type
    ]
    for measurement_type in MeasurementType
}
"""The device types of a thermostat that act on each type of measurement."""

SENSOR_TYPES_BY_MEASUREMENT_TYPE = {
    measurement_type.value: [
        sensor_type.value
        for sensor_type, sensor_class in SENSORS.items()
        if measurement_type in sensor_class.measurement_types
    ]
    for measurement_type in MeasurementType
}
"""The types of sensor that read each type of measurement."""

TEMPERATURE_UNITS = {
    unit.value: {"label": unit.label, "symbol": unit.symbol, "scale": unit.scale, "offset": unit.offset}
    for unit in TemperatureUnit
}
"""The temperature units, each with its label, its symbol and how it converts from Celsius."""


class SettingsForms:
    """The forms of the settings page, described from the configuration classes of the plugin."""

    forms: dict[str, list[dict[str, Any]]]
    """The form of a settings item of each list of the settings, by the name of the list.

    A form is the list of its fields, in the order they are shown. Each field is a dictionary that describes
    the field. Its "path" names it among all the forms, e.g.
    "automations.automation_type=rule.reactions[].reaction_type=output_control.controlled_io" for the output of an
    output control reaction of an automation rule. Two kinds of field hold other forms, under one more key:

    - "variants", for a field that chooses among variants: for each variant, the form with the fields shown after
      it.
    - "nested_item_form", for a field that is a list of nested items, which can be added and removed: the form of
      a nested item.

    Examples:
        A form with a plain field, a field with two variants and a list of nested items::

            [
                {"name": "label", ...},
                {
                    "name": "shape",
                    ...,
                    "variants": [
                        {"value": "circle", ..., "form": [{"name": "radius", ...}]},
                        {"value": "square", ..., "form": [{"name": "side", ...}]},
                    ],
                },
                {"name": "notes", ..., "nested_item_form": [{"name": "text", ...}]},
            ]
    """

    _widget_data: dict[str, Callable[[str, type[BaseConfig]], dict[str, Any]]]
    """The method that gives the data a widget needs to be drawn, by the name of the widget."""

    def __init__(self) -> None:
        """Create the settings forms.

        Raises:
            TypeError: If a widget that this class gives data for is not a widget of the settings.

        """
        # Widget data, checked for unknown widgets
        self._widget_data = {
            "output_setpoint": self._output_setpoint_data,
            "thermostat_sensor": self._thermostat_sensor_data,
        }
        unknown_widgets = sorted(set(self._widget_data) - set(WIDGET_TYPES))
        if unknown_widgets:
            msg = f"Unknown widgets: {', '.join(unknown_widgets)}"
            raise TypeError(msg)

        # Forms
        self.forms = {
            "rpi_inputs": self._describe_form(InputConfig, INPUTS, "rpi_inputs"),
            "rpi_outputs": self._describe_form(OutputConfig, OUTPUTS, "rpi_outputs"),
            "actions": self._describe_form(ActionConfig, ACTIONS, "actions"),
            "automations": self._describe_form(AutomationConfig, AUTOMATIONS, "automations"),
        }

    ##########
    ### Forms
    ##########

    def _describe_form(
        self,
        config_class: type[BaseConfig],
        variant_classes: Mapping[Any, Any],
        path: str,
    ) -> list[dict[str, Any]]:
        descriptions: list[dict[str, Any]] = []
        for description in config_class.describe():
            if description["type"] == "bool" and description["choices"] is None:
                empty: Any = False
            elif description["type"] == "FrozenSet[str]":
                empty = []
            else:
                empty = ""

            get_widget_data = self._widget_data.get(description["widget"])
            widget_data = get_widget_data(description["name"], config_class) if get_widget_data is not None else {}
            field_path = f"{path}.{description['name']}"
            descriptions.append({**description, **widget_data, "empty": empty, "path": field_path})

        if variant_classes:
            names = [description["name"] for description in descriptions]
            variants = []
            for variant_member, variant_class in variant_classes.items():
                variant_path = f"{path}.{config_class.variant_field_name}={variant_member.value}"
                form = self._describe_form(
                    variant_class.config_class,
                    getattr(variant_class, "variant_classes", {}),
                    variant_path,
                )

                for nested_item_list in getattr(variant_class, "nested_item_lists", ()):
                    list_path = f"{variant_path}.{nested_item_list.settings_key}"
                    form.append(
                        {
                            "name": nested_item_list.settings_key,
                            "label": nested_item_list.item_label,
                            "default": None,
                            "empty": [],
                            "path": list_path,
                            "nested_item_form": self._describe_form(
                                nested_item_list.shared_item_config_class,
                                nested_item_list.variant_classes,
                                f"{list_path}[]",
                            ),
                        },
                    )

                variants.append(
                    {
                        "value": variant_member.value,
                        "label": variant_member.label,
                        "help_text": variant_class.config_class.help_text,
                        "help_text_values": variant_class.config_class.help_text_values,
                        "form": [field for field in form if field["name"] not in names],
                    },
                )

            descriptions[names.index(config_class.variant_field_name)]["variants"] = variants

        return descriptions

    ##########
    ### Widgets
    ##########

    def _output_setpoint_data(self, field_name: str, config_class: type[BaseConfig]) -> dict[str, Any]:
        output_field_name = next(
            name for name, type_hint in get_type_hints(config_class).items() if type_hint is OutputId
        )
        output_types = [
            output_type.value
            for output_type, output_class in OUTPUTS.items()
            if field_name in {field.name for field in fields(output_class.setpoint_class)}
        ]
        is_thermostat_target = field_name in {field.name for field in fields(ThermostatSetpoint)}
        return {
            "output_field": output_field_name,
            "visible_if_output_type": {output_field_name: output_types},
            "device_types_by_measurement_type": _DEVICE_TYPES_BY_MEASUREMENT_TYPE if is_thermostat_target else None,
        }

    def _thermostat_sensor_data(self, _field_name: str, config_class: type[BaseConfig]) -> dict[str, Any]:
        device_type_field_name = next(
            name for name, type_hint in get_type_hints(config_class).items() if type_hint is ThermostatDeviceType
        )
        return {
            "device_type_field": device_type_field_name,
            "device_types_by_measurement_type": _DEVICE_TYPES_BY_MEASUREMENT_TYPE,
        }
