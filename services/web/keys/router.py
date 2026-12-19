"""Routing only: WebGateway.set_key / remove_key do the work (service.py)."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException

from mycelium_sdk.keys import KeyFileError

from ..api.deps import Gateway
from ..service import KeysOff, UnknownKey
from .schemas import KeyIn, KeyStatus

router = APIRouter()

NO_GATEWAY = "the model gateway is not answering; it reads the keys file when it starts"


@router.put("/{env}", response_model=KeyStatus, summary="set one model key; the gateway uses it at once")
async def set_key(env: str, req: KeyIn, gw: Gateway) -> KeyStatus:
    try:
        return await gw.set_key(env, req.value.get_secret_value())
    except KeysOff as e:
        raise HTTPException(400, str(e)) from None
    except UnknownKey as e:
        raise HTTPException(404, str(e)) from None
    except ValueError as e:
        raise HTTPException(422, str(e)) from None
    except KeyFileError as e:
        raise HTTPException(500, str(e)) from None
    except TimeoutError as e:
        raise HTTPException(504, str(e) or NO_GATEWAY) from None


@router.delete(
    "/{env}", response_model=KeyStatus, summary="forget a key set here; the one in .env, if any, is used again"
)
async def remove_key(env: str, gw: Gateway) -> KeyStatus:
    try:
        return await gw.remove_key(env)
    except KeysOff as e:
        raise HTTPException(400, str(e)) from None
    except UnknownKey as e:
        raise HTTPException(404, str(e)) from None
    except KeyFileError as e:
        raise HTTPException(500, str(e)) from None
    except TimeoutError as e:
        raise HTTPException(504, str(e) or NO_GATEWAY) from None
