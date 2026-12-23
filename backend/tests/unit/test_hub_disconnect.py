"""A fan who vanishes right after connecting must not cause a server error."""
import asyncio

from starlette.websockets import WebSocketDisconnect, WebSocketState

from app.hub import Hub, Room


class GoneBeforeHello:
    """A WebSocket whose phone lost signal just after the handshake."""

    def __init__(self) -> None:
        self.application_state = WebSocketState.CONNECTED
        self.closed = False

    async def accept(self) -> None:
        pass

    async def send_text(self, text: str) -> None:
        raise WebSocketDisconnect(code=1006)

    async def receive_text(self) -> str:
        await asyncio.sleep(3600)
        return ""

    async def close(self, code: int = 1000) -> None:
        self.closed = True


def test_fan_who_leaves_before_hello_is_a_quiet_disconnect():
    async def run():
        hub = Hub(pool=None)
        room = Room("demo", pool=None)
        room.latest = 42
        hub.rooms["demo"] = room
        ws = GoneBeforeHello()
        await hub.serve(ws, "demo", None, {})  # must not raise
        assert not room.conns, "the connection is forgotten"
        assert ws.closed
    asyncio.run(run())
