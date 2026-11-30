from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from octoprint.access import ADMIN_GROUP, READONLY_GROUP, USER_GROUP
from octoprint.access.permissions import Permissions

from octoprint_enclosure.utils import LabeledEnum, LabeledValue

if TYPE_CHECKING:
    from octoprint.access.permissions import OctoPrintPermission


@dataclass(frozen=True)
class PermissionValue(LabeledValue):
    """A permission of the plugin, with the fields of its definition for OctoPrint."""

    description: str
    """The description of the permission."""

    roles: list[str]
    """The roles of the permission."""

    permissions: list[str]
    """The OctoPrint keys of the permissions it includes."""

    dangerous: bool
    """Whether the permission is dangerous."""

    default_groups: list[str]
    """The groups that have the permission by default."""


class PluginPermission(LabeledEnum):
    """A permission of the plugin."""

    STATUS = PermissionValue(
        value="STATUS",
        label="Status",
        description="Allows to see inputs, outputs, actions and automations, with their state.",
        roles=["status"],
        permissions=[],
        dangerous=False,
        default_groups=[ADMIN_GROUP, USER_GROUP, READONLY_GROUP],
    )
    OUTPUTS_CONTROL = PermissionValue(
        value="OUTPUTS_CONTROL",
        label="Control outputs",
        description="Allows to turn outputs on and off, and to set their duty cycle, color or target. "
        'Includes the "Status" permission.',
        roles=["outputs_control"],
        permissions=["PLUGIN_ENCLOSURE_STATUS"],
        dangerous=True,
        default_groups=[ADMIN_GROUP, USER_GROUP],
    )
    ACTIONS_RUN = PermissionValue(
        value="ACTIONS_RUN",
        label="Run actions",
        description='Allows to run actions, e.g. G-code or shell scripts. Includes the "Status" permission.',
        roles=["actions_run"],
        permissions=["PLUGIN_ENCLOSURE_STATUS"],
        dangerous=True,
        default_groups=[ADMIN_GROUP, USER_GROUP],
    )
    AUTOMATIONS_ENABLE = PermissionValue(
        value="AUTOMATIONS_ENABLE",
        label="Enable and disable automations",
        description='Allows to enable and disable automations. Includes the "Status" permission.',
        roles=["automations_enable"],
        permissions=["PLUGIN_ENCLOSURE_STATUS"],
        dangerous=True,
        default_groups=[ADMIN_GROUP, USER_GROUP],
    )
    SENSORS_TEST = PermissionValue(
        value="SENSORS_TEST",
        label="Test sensors",
        description="Allows to try the settings of a sensor before saving them, by reading it once. "
        'Includes the "Status" permission.',
        roles=["sensors_test"],
        permissions=["PLUGIN_ENCLOSURE_STATUS"],
        dangerous=True,
        default_groups=[ADMIN_GROUP],
    )

    description: str
    """The description of the permission."""

    roles: list[str]
    """The roles of the permission."""

    permissions: list[str]
    """The OctoPrint keys of the permissions it includes."""

    dangerous: bool
    """Whether the permission is dangerous."""

    default_groups: list[str]
    """The groups that have the permission by default."""

    @property
    def octoprint_key(self) -> str:
        """The key OctoPrint gives to the permission."""
        return f"PLUGIN_ENCLOSURE_{self.value}"

    def to_octoprint(self) -> OctoPrintPermission:
        """Get the permission as OctoPrint registered it.

        Returns:
            OctoPrintPermission: The OctoPrint permission.

        """
        return getattr(Permissions, self.octoprint_key)


def get_additional_permissions() -> list[dict]:
    """Describe the plugin permissions, in the format needed by the `octoprint.access.permissions` hook.

    Returns:
        list[dict]: The permissions, each with its key, name, description, roles, the permissions it includes, the
            groups that have it by default, and whether it is dangerous.

    """
    return [
        {
            "key": permission.value,
            "name": permission.label,
            "description": permission.description,
            "roles": permission.roles,
            "permissions": permission.permissions,
            "dangerous": permission.dangerous,
            "default_groups": permission.default_groups,
        }
        for permission in PluginPermission
    ]
