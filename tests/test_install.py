"""Catch missing dependencies that only show up on a fresh install."""

import uvicorn


def test_uvicorn_has_a_websocket_library():
    # Without one, uvicorn silently 404s WebSocket requests and the phone app
    # gets no live updates. Run in a fresh venv from requirements.txt.
    config = uvicorn.Config(app=lambda *a: None, ws="auto")
    config.load()
    assert config.ws_protocol_class is not None, "add 'websockets' to requirements.txt"
