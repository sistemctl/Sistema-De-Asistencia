import asyncio
from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from starlette.concurrency import run_in_threadpool
import json
import logging

from backend.auth import can
from backend.services.web_security import user_from_cookie

logger = logging.getLogger(__name__)

router = APIRouter(tags=["websockets"])

class ConnectionManager:
    def __init__(self):
        self.active_connections: dict[WebSocket, object] = {}  # conexión -> sus áreas, o None si ve a todos

    def connect(self, websocket: WebSocket, areas=None):
        self.active_connections[websocket] = areas

    def disconnect(self, websocket: WebSocket):
        self.active_connections.pop(websocket, None)

    async def broadcast(self, message: dict):
        text = json.dumps(message)
        for connection, areas in list(self.active_connections.items()):
            if areas is not None and "full_name" in message and message.get("department_id") not in areas:
                continue  # la marcación es de un empleado de otra área
            try:
                await connection.send_text(text)
            except Exception as e:  # la desconexión se atiende en su propia ruta
                logger.error(f"Error sending message to websocket: {e}")


manager = ConnectionManager()
main_loop = None
RECHECK_SECONDS = 300


def _listen(websocket: WebSocket, user):
    """Recibe las marcaciones que su cuenta puede ver ahora: los permisos y las áreas pueden cambiar con la pantalla abierta."""
    if can(user, "attendance.view"):
        manager.connect(websocket, user.scope)
    else:
        manager.disconnect(websocket)


@router.websocket("/ws")
async def websocket_endpoint(websocket: WebSocket):
    # Trae nombre, código y foto de quien marca: solo con sesión iniciada
    user = await run_in_threadpool(user_from_cookie, websocket)
    if not user:
        await websocket.close(code=1008)
        return
    await websocket.accept()
    _listen(websocket, user)
    try:
        while True:
            try:
                await asyncio.wait_for(websocket.receive_text(), timeout=RECHECK_SECONDS)
            except asyncio.TimeoutError:
                # La sesión pudo vencer, o la cuenta desactivarse, con la pantalla abierta
                user = await run_in_threadpool(user_from_cookie, websocket)
                if not user:
                    manager.disconnect(websocket)
                    await websocket.close(code=1008)
                    return
                _listen(websocket, user)
    except WebSocketDisconnect:
        manager.disconnect(websocket)
    except Exception as e:
        manager.disconnect(websocket)
        logger.error(f"WebSocket unexpected error: {e}")
