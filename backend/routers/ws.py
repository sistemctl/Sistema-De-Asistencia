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
        self.active_connections: list[WebSocket] = []

    async def connect(self, websocket: WebSocket):
        self.active_connections.append(websocket)
        logger.info(f"WebSocket connected. Total: {len(self.active_connections)}")

    def disconnect(self, websocket: WebSocket):
        if websocket in self.active_connections:
            self.active_connections.remove(websocket)
            logger.info(f"WebSocket disconnected. Total: {len(self.active_connections)}")

    async def broadcast(self, message: dict):
        # Convert dictionary to JSON string
        json_message = json.dumps(message)
        for connection in list(self.active_connections):
            try:
                await connection.send_text(json_message)
            except Exception as e:
                logger.error(f"Error sending message to websocket: {e}")
                # We do not remove here because disconnect might be handling it

manager = ConnectionManager()
main_loop = None
RECHECK_SECONDS = 300

@router.websocket("/ws")
async def websocket_endpoint(websocket: WebSocket):
    # Trae nombre, código y foto de quien marca: solo con sesión iniciada
    user = await run_in_threadpool(user_from_cookie, websocket)
    if not user:
        await websocket.close(code=1008)
        return
    await websocket.accept()
    if can(user, "attendance.view"):
        await manager.connect(websocket)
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
    except WebSocketDisconnect:
        manager.disconnect(websocket)
    except Exception as e:
        manager.disconnect(websocket)
        logger.error(f"WebSocket unexpected error: {e}")
