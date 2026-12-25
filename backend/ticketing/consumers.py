from channels.db import database_sync_to_async
from channels.generic.websocket import AsyncJsonWebsocketConsumer

from .api.access import visible_events
from .services.realtime import group_name

NOT_ALLOWED = 4404


class SeatMapConsumer(AsyncJsonWebsocketConsumer):
    """Sends versioned seat changes. The browser asks for the version now and then ("sync")."""

    group = None

    async def connect(self):
        event_id = self.scope["url_route"]["kwargs"]["event_id"]
        version = await self._version(event_id)
        await self.accept()
        if version is None:
            # Accept first: only then does the browser get to see the close code.
            await self.close(code=NOT_ALLOWED)
            return
        self.event_id = event_id
        self.group = group_name(event_id)
        await self.channel_layer.group_add(self.group, self.channel_name)
        # Read again after joining the group, so that no change can fall in between.
        await self._send_version()

    async def disconnect(self, code):
        if self.group:
            await self.channel_layer.group_discard(self.group, self.channel_name)

    async def receive_json(self, content, **kwargs):
        if self.group and isinstance(content, dict) and content.get("type") == "sync":
            await self._send_version()

    async def seatmap_message(self, message):
        await self.send_json(message["payload"])

    async def _send_version(self):
        version = await self._version(self.event_id)
        if version is None:
            await self.close(code=NOT_ALLOWED)
        else:
            await self.send_json({"type": "version", "version": version})

    @database_sync_to_async
    def _version(self, event_id):
        user = self.scope["user"]
        return visible_events(user).filter(id=event_id).values_list("seat_version", flat=True).first()
