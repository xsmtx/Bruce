"""Trivial example plugin: current date/time. Also the reference implementation
new plugins should copy."""

from __future__ import annotations

from datetime import datetime

from bruce.plugins.base import Plugin, ToolSpec


async def _get_current_datetime() -> str:
    return datetime.now().strftime("%A, %Y-%m-%d %H:%M:%S")


class DateTimePlugin(Plugin):
    name = "datetime"
    description = "Provides the current date and time."

    def tools(self) -> list[ToolSpec]:
        return [
            ToolSpec(
                name="get_current_datetime",
                description="Get the current local date and time.",
                parameters={"type": "object", "properties": {}, "required": []},
                handler=_get_current_datetime,
            )
        ]
