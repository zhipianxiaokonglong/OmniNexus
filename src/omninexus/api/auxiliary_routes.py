"""Minimal management API for the optional auxiliary director.

The side channel stores only a provider reference. Provider keys stay in the
custom provider store (AES-GCM encrypted on disk) and are never returned here.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Request

from omninexus.api.auxiliary_schemas import AuxiliaryPayload
from omninexus.auxiliary.contract import AUXILIARY_CONTRACT_VERSION, public_settings
from omninexus.config import AuxiliaryConfig
from omninexus.core.models import ContentPart
from omninexus.errors import ErrorCode, OmniError
from omninexus.gateway.router import Gateway
from omninexus.providers.service import ProviderService

router = APIRouter(prefix="/v1")


def _director(request: Request) -> Any:
    return request.app.state.auxiliary


def _store(request: Request) -> Any:
    return request.app.state.auxiliary_store


def _service(request: Request) -> ProviderService:
    return request.app.state.provider_service


async def _ref_available(request: Request, ref: str) -> bool:
    service = _service(request)
    kind, provider_id, model = service.resolve_ref(ref)
    return await service.validate_target(kind, provider_id, model)


def _payload(request: Request, settings: AuxiliaryConfig, *, has_override: bool) -> dict[str, Any]:
    return {
        "auxiliary": public_settings(settings),
        "contractVersion": AUXILIARY_CONTRACT_VERSION,
        "hasOverride": has_override,
        "state": _director(request).describe(),
        "modes": [
            {"id": "inherit", "label": "跟随主路（同一模型）"},
            {"id": "custom", "label": "独立提供方 / 模型"},
            {"id": "disabled", "label": "显式关闭"},
        ],
        "storage": "设置保存在本机 app_settings；API Key 仍由自定义提供方加密存储。",
    }


@router.get("/auxiliary")
async def get_auxiliary(request: Request) -> dict[str, Any]:
    settings = _director(request).settings
    return _payload(
        request,
        settings,
        has_override=await _store(request).has_override(),
    )


@router.put("/auxiliary")
async def put_auxiliary(request: Request, body: AuxiliaryPayload) -> dict[str, Any]:
    try:
        settings = AuxiliaryConfig.model_validate(body.model_dump())
    except ValueError as exc:
        raise OmniError(
            ErrorCode.INVALID_INPUT,
            f"旁路设置不合法：{exc}",
            status_code=422,
        ) from exc

    if settings.enabled and settings.mode == "custom":
        ref = settings.provider_ref.strip()
        if not ref:
            raise OmniError(
                ErrorCode.INVALID_INPUT,
                "custom 模式必须选择一个旁路提供方/模型。",
                status_code=422,
            )
        if not await _ref_available(request, ref):
            raise OmniError(
                ErrorCode.MODEL_UNAVAILABLE,
                "旁路绑定的提供方或模型不可用，请先在自定义提供方中启用并验证。",
                status_code=422,
                details={"providerRef": ref},
            )

    store = _store(request)
    await store.save(settings)
    _director(request).update(settings)
    return _payload(request, settings, has_override=True)


@router.post("/auxiliary/probe")
async def probe_auxiliary(request: Request) -> dict[str, Any]:
    director = _director(request)
    if not director.enabled:
        return {"probe": {"status": "disabled", "mode": director.settings.mode}}

    service = _service(request)
    gateway: Gateway = request.app.state.gateway
    defaults = await service.defaults()
    ref = service.canonical_ref(
        defaults.provider_kind, defaults.provider_id, defaults.model
    )
    try:
        main_plan = gateway.plan(ref, [ContentPart(modality="text", content="ping")])
    except OmniError as exc:
        return {
            "probe": {
                "status": "unavailable",
                "mode": director.settings.mode,
                "degraded": True,
                "reason": exc.code.value,
            }
        }
    return {"probe": await director.probe(main_plan)}
