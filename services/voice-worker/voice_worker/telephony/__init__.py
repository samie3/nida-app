"""Phone bridge: connects real phone calls (Asterisk on the SIM Box) to a call handler.

Kept apart from the conversation engine (`voice_worker.engine`, step 1.5) on purpose. The only
link between the two is the handler registry in `handlers.py`: the engine registers an "agent"
handler, and the bridge hands it a `CallSession` (8 kHz audio in/out, hang up, events).

    main.py:  from voice_worker.telephony import install;  install(app)
"""

import contextlib

from voice_worker.telephony.handlers import register_handler
from voice_worker.telephony.session import CallSession


def install(app) -> None:
    """Add /telephony/* routes and start/stop the AudioSocket server with the app."""
    from voice_worker.telephony import router as telephony_router

    app.include_router(telephony_router.router)
    inner = app.router.lifespan_context

    @contextlib.asynccontextmanager
    async def lifespan(a):
        await telephony_router.startup()
        try:
            async with inner(a) as state:
                yield state
        finally:
            await telephony_router.shutdown()

    app.router.lifespan_context = lifespan


__all__ = ["CallSession", "install", "register_handler"]
