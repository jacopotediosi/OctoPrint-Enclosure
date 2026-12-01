from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import TYPE_CHECKING

from flask import jsonify, make_response

if TYPE_CHECKING:
    from collections.abc import Iterable

    from flask import Response


@dataclass(frozen=True)
class SettingsItemResponse:
    """A settings item: an input, output, action or automation."""

    id: int
    """The id of the settings item, unique among the settings items of its kind."""

    type: str
    """The type of the settings item."""

    label: str
    """The label given to the settings item."""


@dataclass(frozen=True)
class ErrorResponse:
    """Why a request failed."""

    errors: list[str]
    """The problems found in the request, one message each."""


def settings_item_response(settings_item: SettingsItemResponse) -> Response:
    """Build the response with a settings item.

    Args:
        settings_item (SettingsItemResponse): The settings item.

    Returns:
        Response: The response, with the settings item as a JSON object.

    """
    return jsonify(asdict(settings_item))


def settings_items_response(settings_items: Iterable[SettingsItemResponse]) -> Response:
    """Build the response with a list of settings items.

    Args:
        settings_items (Iterable[SettingsItemResponse]): The settings items.

    Returns:
        Response: The response, with the settings items as a JSON list ordered by id.

    """
    return jsonify(
        [asdict(settings_item) for settings_item in sorted(settings_items, key=lambda settings_item: settings_item.id)],
    )


def error_response(status: int, *errors: str) -> Response:
    """Build the response of a failed request.

    Args:
        status (int): The HTTP status code.
        *errors (str): The problems found in the request, one message each.

    Returns:
        Response: The response, with the messages in a JSON object.

    """
    return make_response(jsonify(asdict(ErrorResponse(list(errors)))), status)
