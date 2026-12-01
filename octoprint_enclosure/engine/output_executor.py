from __future__ import annotations

import logging
import queue
import threading
from typing import TYPE_CHECKING

from octoprint_enclosure.outputs import OutputError, OutputSetState, Switchable, ThermostatOutput

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable

    from typing_extensions import Protocol

    from octoprint_enclosure.frontend import Frontend
    from octoprint_enclosure.outputs import Outputs, Setpoint

    class _Command(Protocol):
        """A function running a command on the OutputExecutor thread."""

        @property
        def __name__(self) -> str: ...

        def __call__(self) -> None: ...


COMMAND_TIMEOUT_SECONDS = 5
"""The maximum seconds a caller waits for a command to be done."""

SHUTDOWN_TIMEOUT_SECONDS = 15
"""The maximum seconds to wait during the shutdown."""


class _Shutdown:
    """The OutputExecutor shuts down."""


class OutputExecutor:
    """Executes the commands to the outputs, on a thread of its own.

    This is the only place that commands the outputs: from anywhere else they are only read. Every command runs on
    this one thread, one at a time and in the order it was asked, so two commands never write the output
    together.
    """

    _outputs: Outputs
    _frontend: Frontend
    _logger: logging.Logger

    _on_states: dict[int, bool | None]
    """Whether each output is on, by its id, or None if it can't be read."""

    _update_ui_outputs_already_requested: bool
    """Whether an outputs UI update has already been requested."""

    _shutting_down: bool
    """Whether the executor is shutting down, and discards every command."""

    _queue: queue.Queue[tuple[threading.Event, _Command] | _Shutdown]
    """The commands to run, in order, each with the event set once it is done."""

    _lock: threading.Lock
    """Held by every put in the queue."""

    _thread: threading.Thread

    def __init__(self, outputs: Outputs, frontend: Frontend, logger: logging.Logger) -> None:
        """Create the executor and start executing.

        Args:
            outputs (Outputs): The outputs.
            frontend (Frontend): The frontend handler.
            logger (logging.Logger): The logger to write to.

        """
        self._outputs = outputs
        self._frontend = frontend
        self._logger = logger.getChild("OutputExecutor")
        self._on_states = {}
        self._update_ui_outputs_already_requested = False
        self._shutting_down = False
        self._queue = queue.Queue()
        self._lock = threading.Lock()
        self._thread = threading.Thread(target=self._run, name="EnclosureOutputExecutor", daemon=True)
        self._thread.start()

    def load_outputs(self, outputs_settings: Iterable[dict], *, wait: bool = False) -> None:
        """Load the outputs from their settings.

        Args:
            outputs_settings (Iterable[dict]): The settings of the outputs.
            wait (bool): Whether to wait for the load, up to the command timeout.

        """

        def load_outputs() -> None:
            try:
                self._outputs.load(outputs_settings)
            except Exception:
                self._logger.exception("Error loading the outputs")

            self._on_states = {output.config.index_id: output.is_on() for output in self._outputs.get_all()}

        self._submit(load_outputs, wait=wait)

    def control(
        self,
        index_id: int,
        set_state: OutputSetState,
        setpoint: Setpoint | None,
        *,
        origin: str,
        log_level: int = logging.INFO,
    ) -> None:
        """Turn an output on or off, or toggle it.

        Args:
            index_id (int): The id of the output.
            set_state (OutputSetState): What to do with the output.
            setpoint (Setpoint | None): The setpoint the output is turned on to, or None if it is turned off.
            origin (str): Who asks for it, e.g. "automation 40", "API", etc.
            log_level (int): The level at which the change of the output is logged.

        """

        def control() -> None:
            try:
                output = self._get_switchable(index_id, setpoint)

                if set_state is OutputSetState.TOGGLE:
                    is_on = output.is_on()
                    if is_on is None:
                        self._logger.debug("Can't toggle output %s: it can't be read", index_id)
                        return
                    on = not is_on
                else:
                    on = set_state is OutputSetState.ON

                if not on:
                    output.turn_off()
                elif setpoint is None:
                    self._logger.debug("Can't turn on output %s: there is no setpoint", index_id)
                    return
                else:
                    output.turn_on(setpoint)
            except OutputError as error:
                self._logger.debug("Can't control output %s: %s", index_id, error)
            except Exception:
                self._logger.exception("Error controlling output %s", index_id)
            else:
                is_on = output.is_on()
                self._log_state_change(index_id, origin, log_level, on=on if is_on is None else is_on)
                self._queue_update_ui_outputs()

        self._submit(control, wait=False)

    def switch_thermostat(self, index_id: int, *, on: bool, origin: str, reason: str) -> None:
        """Turn the device of a thermostat on or off.

        Args:
            index_id (int): The id of the thermostat.
            on (bool): Whether to turn the device on or off.
            origin (str): Who asks for it, e.g. "thermostat 3".
            reason (str): Why it is asked, e.g. "reading 25.0, target 30.0", "no reading", etc.

        """

        def switch_thermostat() -> None:
            try:
                self._outputs.get(index_id, ThermostatOutput).switch.set(on=on)
            except OutputError as error:
                self._logger.debug("Can't write on output %s: %s", index_id, error)
            except Exception:
                self._logger.exception("Error writing on output %s", index_id)
            else:
                self._log_state_change(index_id, f"{origin}: {reason}", logging.INFO, on=on)

            self._queue_update_ui_outputs()

        self._submit(switch_thermostat, wait=False)

    def shutdown(self) -> None:
        """Turn every output off and stop executing.

        The commands still queued are discarded, and so is every command asked from now on.
        """
        with self._lock:
            self._shutting_down = True
            self._queue.put(_Shutdown())
        self._thread.join(timeout=SHUTDOWN_TIMEOUT_SECONDS)
        if self._thread.is_alive():
            self._logger.warning("The outputs are not all off after %s s", SHUTDOWN_TIMEOUT_SECONDS)

    def update_ui_outputs(self) -> None:
        """Update the outputs in the UI once the commands queued so far are executed."""
        self._submit(self._queue_update_ui_outputs, wait=False)

    def run_after_commands(self, callback: Callable[[], object]) -> None:
        """Call a function once the commands queued so far are executed.

        Args:
            callback (Callable[[], object]): The function to call, on the thread of the executor.

        """

        def run_after_commands() -> None:
            callback()

        self._submit(run_after_commands, wait=False)

    def _get_switchable(self, index_id: int, setpoint: Setpoint | None = None) -> Switchable:
        output = self._outputs.get(index_id)
        if not isinstance(output, Switchable):
            msg = "The output is not turned on and off directly"
            raise TypeError(msg)
        if setpoint is not None and not isinstance(setpoint, output.setpoint_class):
            msg = f"The setpoint must be a {output.setpoint_class.__name__}, not a {type(setpoint).__name__}"
            raise OutputError(msg)
        return output

    def _log_state_change(self, index_id: int, origin: str, log_level: int, *, on: bool) -> None:
        if self._on_states.get(index_id) == on:
            return

        self._on_states[index_id] = on
        self._logger.log(log_level, "Output %s turned %s by %s", index_id, "on" if on else "off", origin)

    def _queue_update_ui_outputs(self) -> None:
        def update_ui_outputs() -> None:
            self._update_ui_outputs_already_requested = False
            try:
                self._frontend.update_outputs()
            except Exception:
                self._logger.exception("Error updating the outputs in the UI")

        if self._update_ui_outputs_already_requested:
            return

        self._submit(update_ui_outputs, wait=False)
        self._update_ui_outputs_already_requested = True

    def _submit(self, command: _Command, *, wait: bool) -> None:
        with self._lock:
            if self._shutting_down:
                return

            done = threading.Event()
            self._queue.put((done, command))

        if wait and not done.wait(timeout=COMMAND_TIMEOUT_SECONDS):
            self._logger.warning("Command %s not done after %s s", command.__name__, COMMAND_TIMEOUT_SECONDS)

    def _run(self) -> None:
        while True:
            item = self._queue.get()

            # Turn every output off and end the thread when the executor is shut down
            if isinstance(item, _Shutdown):
                for output in self._outputs.get_all():
                    try:
                        output.turn_off()
                    except OutputError as error:
                        self._logger.debug("Can't turn off output %s: %s", output.config.index_id, error)
                    except Exception:
                        self._logger.exception("Error turning off output %s", output.config.index_id)
                    else:
                        self._log_state_change(output.config.index_id, "shutdown", logging.INFO, on=False)
                return

            # Discard the command if the executor is shutting down
            done, command = item
            if self._shutting_down:
                done.set()
                continue

            # Run the command
            try:
                command()
            except Exception:
                self._logger.exception("Error running command %s", command.__name__)
            done.set()
