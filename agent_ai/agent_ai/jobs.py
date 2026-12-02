"""Keep job streams responsive to browser disconnects and server shutdown."""
from __future__ import annotations

import asyncio


async def stream_job_messages(websocket, queue):
    receive = asyncio.create_task(websocket.receive())
    queued = None
    try:
        while True:
            if queued is None:
                queued = asyncio.create_task(queue.get())
            done, _ = await asyncio.wait({receive, queued}, return_when=asyncio.FIRST_COMPLETED)
            if receive in done:
                if receive.result()["type"] == "websocket.disconnect":
                    return
                receive = asyncio.create_task(websocket.receive())
            if queued in done:
                message = queued.result()
                queued = None
                yield message
                if message.get("type") in {"completed", "failed"}:
                    return
    finally:
        pending = [task for task in (receive, queued) if task is not None]
        for task in pending:
            task.cancel()
        await asyncio.gather(*pending, return_exceptions=True)
