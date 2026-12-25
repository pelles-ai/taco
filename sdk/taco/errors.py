"""Exceptions TACO task handlers can raise."""

from __future__ import annotations

from typing import Any


class TacoTaskError(Exception):
    """Fail the current task with a message the caller is allowed to see.

    Raise it from a task handler for expected, caller-facing problems::

        if not input_data.get("lineItems"):
            raise TacoTaskError("bom-v1 input has no lineItems")

    The task ends ``failed`` with ``str(exc)`` as its status message. Any
    other exception also fails the task, but the caller only gets a generic
    message with an error id; the details go to the server log under that
    id. That keeps connection strings, file paths and stack details out of
    responses to other companies' agents.
    """


class InputRequired(Exception):
    """Ask the caller a question instead of finishing the task.

    Raise it from a task handler when something is missing that only the
    caller knows::

        known = all_input(task)  # this message and the ones before it
        if "voltage" not in known:
            raise InputRequired("Is the new unit 208 V or 480 V?")

    The task waits in A2A's ``input-required`` state with the question as its
    status message. ``data`` is sent along as a data part, for callers that
    are software. The caller answers with another message to the same task
    (``TacoClient.send_message(..., task_id=task.id)``), and the handler runs
    again. ``input_data`` is then only the answer; :func:`taco.all_input` has
    everything the caller sent.

    The question goes to the other company, so keep internal details out.
    """

    def __init__(self, question: str, *, data: dict[str, Any] | None = None) -> None:
        super().__init__(question)
        self.question = question
        self.data = data
