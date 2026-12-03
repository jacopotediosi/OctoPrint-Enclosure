from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import TYPE_CHECKING, ClassVar, Dict, List

from flask import jsonify
from octoprint.access.permissions import Permissions

from octoprint_enclosure.engine.requirement_checker import CHECKED_SETTINGS_LISTS
from octoprint_enclosure.inputs import InputType
from octoprint_enclosure.inputs.sensors.base import SensorType
from octoprint_enclosure.permissions import PluginPermission

from .base import BaseApi
from .bodies import Body
from .responses import error_response
from .routes import route

if TYPE_CHECKING:
    from flask import Response

    from octoprint_enclosure.engine import RequirementChecker
    from octoprint_enclosure.plugin_context import PluginContext
    from octoprint_enclosure.settings import Settings


@dataclass(frozen=True)
class RequirementsCheckBody(Body):
    """The settings items whose requirements to check."""

    examples: ClassVar[dict] = {
        "Check an input with a BME280 sensor on the I2C bus 1": {
            "settings_lists": {
                "rpi_inputs": [
                    {
                        "index_id": 1,
                        "label": "Enclosure",
                        "input_type": InputType.SENSOR.value,
                        "temp_sensor_type": SensorType.BME280.value,
                        "temp_sensor_navbar": True,
                        "show_graph_temp": False,
                        "show_graph_humidity": False,
                        "temp_sensor_i2cbus": 1,
                        "temp_sensor_address": "0x76",
                    },
                ],
            },
        },
    }

    settings_lists: Dict[str, List[dict]]  # noqa: UP006 - Body.from_json evaluates, and dict[...] fails on Python < 3.9
    """The settings items to check, by settings list: for each settings list, settings items of
    `plugins.enclosure.<settings list>` in the OctoPrint settings (`GET /api/settings`)."""


@dataclass(frozen=True)
class UnmetRequirementResponse:
    """A requirement of a settings item that the system doesn't meet, with what to do to meet it."""

    settings_list: str = field(metadata={"enum": list(CHECKED_SETTINGS_LISTS)})
    """The settings list of the settings item."""

    id: int
    """The id of the settings item."""

    type_field: str = field(metadata={"examples": ["temp_sensor_type"]})
    """The field of the settings item that chose the type with the requirement."""

    message_template: str = field(
        metadata={
            "examples": [
                (
                    "The I2C bus %(bus)s doesn't exist: add the overlay that makes it to <code>config.txt</code>, e.g. "
                    "<code>dtoverlay=i2c-gpio,bus=%(bus)s</code>, and reboot."
                ),
            ],
        },
    )
    """Why the requirement is not met and what to do, in HTML. Can contain `%(name)s` placeholders for translation
    purposes."""

    message_values: dict = field(metadata={"examples": [{"bus": 3}]})
    """The values of the placeholders of the message template, by name."""


@dataclass(frozen=True)
class SettingsItemIdResponse:
    """A settings item, by its settings list and its id."""

    settings_list: str = field(metadata={"enum": list(CHECKED_SETTINGS_LISTS)})
    """The settings list of the settings item."""

    id: int
    """The id of the settings item."""


class RequirementsApi(BaseApi):
    """The HTTP API of the requirements: what the system must provide for the settings items to work."""

    _requirement_checker: RequirementChecker
    _settings: Settings

    def __init__(self, plugin_context: PluginContext) -> None:
        """Create the API.

        Args:
            plugin_context (PluginContext): The plugin context.

        """
        super().__init__(plugin_context)
        self._requirement_checker = plugin_context.requirement_checker
        self._settings = plugin_context.settings

    @route(
        "GET",
        "/requirements/unmet",
        permission=PluginPermission.STATUS,
        responses={200: [SettingsItemIdResponse]},
    )
    def get_unmet_requirements(self) -> Response:
        """List the saved settings items with requirements that the system doesn't meet.

        The requirements themselves, with what to do, come from `POST /requirements/check`.
        """  # noqa: DOC201 - the OpenAPI documentation is built from this docstring
        settings_items = [
            SettingsItemIdResponse(settings_list=settings_item.settings_list, id=settings_item.index_id)
            for settings_item in self._requirement_checker.check_saved_settings_items(self._settings)
        ]
        return jsonify([asdict(settings_item) for settings_item in settings_items])

    @route(
        "POST",
        "/requirements/check",
        permission=Permissions.SETTINGS,
        body=RequirementsCheckBody,
        responses={200: [UnmetRequirementResponse]},
    )
    def check_requirements(self, body: RequirementsCheckBody) -> Response:
        """Check the requirements of some settings items and list the unmet ones."""
        unknown_settings_lists = ", ".join(
            f"'{settings_list}'" for settings_list in body.settings_lists if settings_list not in CHECKED_SETTINGS_LISTS
        )
        if unknown_settings_lists:
            return error_response(422, f"Unknown settings lists: {unknown_settings_lists}.")

        responses = [
            UnmetRequirementResponse(
                settings_list=settings_list,
                id=requirements_check_outcome.index_id,
                type_field=requirements_check_outcome.type_field_name,
                message_template=unmet_requirement.message_template,
                message_values=dict(unmet_requirement.message_values),
            )
            for settings_list, settings_items in body.settings_lists.items()
            for requirements_check_outcome in self._requirement_checker.check_settings_items(
                settings_list,
                settings_items,
            )
            for unmet_requirement in requirements_check_outcome.unmet
        ]
        return jsonify([asdict(response) for response in responses])
