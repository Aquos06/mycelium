"""Every domain router mounted under /api/v1. Prefixes and tags are declared here, not in the domains,
so this file is the one place the whole URL surface can be read:

    POST /api/v1/chat              say something to Main
    POST /api/v1/chat/feedback     answer an out.ask, vote on an out.say
    POST /api/v1/chat/uploads      keep a file to attach to a message (the body is the file; never the bus)
    GET  /api/v1/chat/uploads/{id} that file again, for the thread to show
    DELETE /api/v1/chat/uploads/{id} forget one taken off a message before it was sent
    GET  /api/v1/connectors        the connectors (outside services), each with its state and tools
    PUT  /api/v1/connectors/{name} add one, or change its address or token (written to a file, never the bus)
    PATCH /api/v1/connectors/{name} pause or resume it; allow or stop a tool that changes things
    DELETE /api/v1/connectors/{name} remove it and forget its token or sign-in
    POST /api/v1/connectors/{name}/oauth  an address to open to sign in at the service
    GET  /api/v1/connectors/oauth/…  the two steps of that sign-in the browser makes itself (outside the token gate)
    GET  /api/v1/events            the recent bus events
    PUT  /api/v1/keys/{env}        set a model key from the settings page (written to the keys file, never the bus)
    DELETE /api/v1/keys/{env}      forget it
    GET  /api/v1/modules/{name}/views   a module's page: its views, built from what it answers now
    GET  /api/v1/views             the views kept in chat, each built from what its module answers now
    DELETE /api/v1/views/{module}/{id}  take one away
    WS   /api/v1/events/ws         every new bus event
    POST /api/v1/rpc/{subject}     request/reply on any rpc.* subject
    GET  /api/v1/system/health     the gateway's state (and the app's login check)

`responses` documents the refusal envelope once for the whole surface.
"""

from __future__ import annotations

from fastapi import APIRouter

from ..chat.router import router as chat_router
from ..connectors.router import router as connectors_router
from ..events.router import router as events_router
from ..keys.router import router as keys_router
from ..modules.router import router as modules_router
from ..rpc.router import router as rpc_router
from ..system.router import router as system_router
from ..views.router import router as views_router
from .schemas import ErrorResponse

PREFIX = "/api/v1"

api_router = APIRouter(
    prefix=PREFIX,
    responses={
        400: {"model": ErrorResponse},
        401: {"model": ErrorResponse},
        404: {"model": ErrorResponse},
        422: {"model": ErrorResponse},
        504: {"model": ErrorResponse},
    },
)

api_router.include_router(chat_router, prefix="/chat", tags=["chat"])
api_router.include_router(connectors_router, prefix="/connectors", tags=["connectors"])
api_router.include_router(events_router, prefix="/events", tags=["events"])
api_router.include_router(keys_router, prefix="/keys", tags=["keys"])
api_router.include_router(modules_router, prefix="/modules", tags=["modules"])
api_router.include_router(rpc_router, prefix="/rpc", tags=["rpc"])
api_router.include_router(system_router, prefix="/system", tags=["system"])
api_router.include_router(views_router, prefix="/views", tags=["views"])
