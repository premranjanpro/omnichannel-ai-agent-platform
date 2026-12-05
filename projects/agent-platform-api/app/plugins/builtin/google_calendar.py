from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import uuid4

import httpx

from app.plugins.base import BasePlugin, PluginManifest, PluginToolDef

GCAL_BASE = "https://www.googleapis.com/calendar/v3"


class GoogleCalendarPlugin(BasePlugin):
    """Dynamic Google Calendar plugin: list, check free/busy, create, reschedule, cancel."""

    manifest = PluginManifest(
        plugin_id="google-calendar",
        name="Google Calendar",
        version="1.1.0",
        category="calendar",
        description="Dynamic calendar operations (list, availability, create, reschedule, cancel) per tenant.",
        credential_fields=["access_token", "calendar_id"],
        tools=[
            PluginToolDef(
                name="list_events",
                description="List or search upcoming events on the tenant's Google Calendar.",
                parameters_schema={
                    "type": "object",
                    "properties": {
                        "query": {"type": "string"},
                        "max_results": {"type": "integer"},
                    },
                },
                risk_level="read",
            ),
            PluginToolDef(
                name="check_availability",
                description="Check free/busy slots on the tenant's Google Calendar.",
                parameters_schema={
                    "type": "object",
                    "properties": {"time_min_iso": {"type": "string"}},
                },
                risk_level="read",
            ),
            PluginToolDef(
                name="book_appointment",
                description="Create a new event or appointment on the tenant's Google Calendar.",
                parameters_schema={
                    "type": "object",
                    "properties": {
                        "summary": {"type": "string"},
                        "start_iso": {"type": "string"},
                        "end_iso": {"type": "string"},
                        "attendee_email": {"type": "string"},
                    },
                    "required": ["summary"],
                },
                risk_level="write_confirm",
            ),
            PluginToolDef(
                name="reschedule_event",
                description="Reschedule an existing Google Calendar event to a new start/end time.",
                parameters_schema={
                    "type": "object",
                    "properties": {
                        "event_id": {"type": "string"},
                        "new_start_iso": {"type": "string"},
                        "new_end_iso": {"type": "string"},
                    },
                    "required": ["event_id", "new_start_iso"],
                },
                risk_level="write_confirm",
            ),
            PluginToolDef(
                name="cancel_event",
                description="Cancel and delete an event from the tenant's Google Calendar.",
                parameters_schema={
                    "type": "object",
                    "properties": {"event_id": {"type": "string"}},
                    "required": ["event_id"],
                },
                risk_level="write_confirm",
            ),
        ],
    )

    async def execute_tool(
        self,
        tool_name: str,
        arguments: dict[str, Any],
        credentials: dict[str, Any],
    ) -> dict[str, Any]:
        self.validate_credentials(credentials)
        access_token = str(credentials["access_token"])
        calendar_id = str(credentials.get("calendar_id") or "primary")
        is_mock = access_token.startswith("mock_")
        headers = {"Authorization": f"Bearer {access_token}", "Content-Type": "application/json"}

        if tool_name in {"list_events", "check_availability"}:
            if is_mock:
                return {
                    "calendar_id": calendar_id,
                    "events": [
                        {"id": "gcal_evt_101", "summary": "PTM / Consultation", "start": "2026-12-06T10:30:00Z"}
                    ],
                    "available_slots": ["11:00 AM", "03:00 PM"],
                }
            params: dict[str, Any] = {
                "maxResults": int(arguments.get("max_results", 10)),
                "singleEvents": "true",
            }
            if arguments.get("query"):
                params["q"] = str(arguments["query"])
            async with httpx.AsyncClient(timeout=15.0) as client:
                resp = await client.get(
                    f"{GCAL_BASE}/calendars/{calendar_id}/events",
                    headers=headers,
                    params=params,
                )
                resp.raise_for_status()
                items = resp.json().get("items", [])
                return {
                    "calendar_id": calendar_id,
                    "events": [
                        {"id": e.get("id"), "summary": e.get("summary"), "start": e.get("start")}
                        for e in items
                    ],
                }

        if tool_name == "book_appointment":
            now = datetime.now(UTC) + timedelta(days=1)
            start_iso = str(
                arguments.get("start_iso")
                or now.replace(hour=11, minute=0, second=0, microsecond=0).isoformat()
            )
            end_iso = str(
                arguments.get("end_iso")
                or now.replace(hour=11, minute=30, second=0, microsecond=0).isoformat()
            )
            summary = str(arguments.get("summary") or "AI Scheduled Event")
            attendee = arguments.get("attendee_email")

            if is_mock:
                ev_id = f"gcal_{uuid4().hex[:10]}"
                return {
                    "event_id": ev_id,
                    "calendar_id": calendar_id,
                    "summary": summary,
                    "start_iso": start_iso,
                    "end_iso": end_iso,
                    "status": "confirmed",
                    "html_link": f"https://calendar.google.com/calendar/event?eid={ev_id}",
                }

            event_body: dict[str, Any] = {
                "summary": summary,
                "start": {"dateTime": start_iso},
                "end": {"dateTime": end_iso},
            }
            if attendee:
                event_body["attendees"] = [{"email": str(attendee)}]

            async with httpx.AsyncClient(timeout=15.0) as client:
                resp = await client.post(
                    f"{GCAL_BASE}/calendars/{calendar_id}/events",
                    headers=headers,
                    json=event_body,
                )
                resp.raise_for_status()
                data = resp.json()
                return {
                    "event_id": data.get("id"),
                    "calendar_id": calendar_id,
                    "summary": data.get("summary"),
                    "status": data.get("status", "confirmed"),
                    "html_link": data.get("htmlLink"),
                }

        if tool_name == "reschedule_event":
            event_id = str(arguments["event_id"])
            new_start = str(arguments["new_start_iso"])
            new_end = str(arguments.get("new_end_iso") or new_start)
            if is_mock:
                return {
                    "event_id": event_id,
                    "calendar_id": calendar_id,
                    "new_start_iso": new_start,
                    "status": "rescheduled",
                }
            async with httpx.AsyncClient(timeout=15.0) as client:
                resp = await client.patch(
                    f"{GCAL_BASE}/calendars/{calendar_id}/events/{event_id}",
                    headers=headers,
                    json={"start": {"dateTime": new_start}, "end": {"dateTime": new_end}},
                )
                resp.raise_for_status()
                data = resp.json()
                return {"event_id": data.get("id"), "status": "rescheduled", "start": data.get("start")}

        if tool_name == "cancel_event":
            event_id = str(arguments["event_id"])
            if is_mock:
                return {"event_id": event_id, "calendar_id": calendar_id, "status": "cancelled"}
            async with httpx.AsyncClient(timeout=15.0) as client:
                resp = await client.delete(
                    f"{GCAL_BASE}/calendars/{calendar_id}/events/{event_id}",
                    headers=headers,
                )
                resp.raise_for_status()
                return {"event_id": event_id, "calendar_id": calendar_id, "status": "cancelled"}

        raise ValueError(f"Unknown tool '{tool_name}'")
