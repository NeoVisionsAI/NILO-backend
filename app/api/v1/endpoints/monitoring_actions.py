"""Acciones rápidas: catálogo multiidioma y registros por sesión."""

from beanie import PydanticObjectId
from fastapi import APIRouter, Depends, HTTPException, Query, Response, status

from app.api.deps import get_current_user, require_root, require_staff
from app.models.base import ensure_utc, utcnow
from app.models.monitoring_action_type import ActionTypeLabels, MonitoringActionType
from app.models.monitoring_session_action import MonitoringSessionAction
from app.models.user import User
from app.schemas.monitoring_action import (
    MonitoringActionTypeAdminOut,
    MonitoringActionTypeCreate,
    MonitoringActionTypeOut,
    MonitoringActionTypeUpdate,
    MonitoringSessionActionCreate,
    MonitoringSessionActionOut,
    MonitoringSessionActionUpdate,
)
from app.services.monitoring_action_catalog import (
    get_action_type_or_404,
    localize_type,
    normalize_lang,
)
from app.services.monitoring_session import require_session

router = APIRouter()


@router.get("/types", response_model=list[MonitoringActionTypeOut])
async def list_action_types(
    lang: str = Query("es", description="Idioma ISO 639-1: es, en, fr, …"),
    include_inactive: bool = False,
    _: User = Depends(get_current_user),
) -> list[MonitoringActionTypeOut]:
    """Catálogo localizado para el selector del front."""
    lang_n = normalize_lang(lang)
    query = MonitoringActionType.find_all().sort(+MonitoringActionType.code)
    if not include_inactive:
        query = MonitoringActionType.find(MonitoringActionType.is_active == True)  # noqa: E712
    docs = await query.to_list()
    return [MonitoringActionTypeOut(**localize_type(d, lang_n)) for d in docs]


@router.get("/types/{code}", response_model=MonitoringActionTypeOut)
async def get_action_type(
    code: int,
    lang: str = Query("es"),
    _: User = Depends(get_current_user),
) -> MonitoringActionTypeOut:
    doc = await get_action_type_or_404(code, must_be_active=False)
    return MonitoringActionTypeOut(**localize_type(doc, normalize_lang(lang)))


@router.post(
    "/types",
    response_model=MonitoringActionTypeAdminOut,
    status_code=status.HTTP_201_CREATED,
)
async def admin_create_action_type(
    payload: MonitoringActionTypeCreate,
    _: User = Depends(require_root),
) -> MonitoringActionType:
    other = await MonitoringActionType.find_one(
        MonitoringActionType.code == payload.code
    )
    if other is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Action type code already exists",
        )
    doc = MonitoringActionType(
        code=payload.code,
        labels=payload.labels,
        is_active=True,
        is_other=payload.is_other,
    )
    await doc.insert()
    return doc


@router.patch("/types/{code}", response_model=MonitoringActionTypeAdminOut)
async def admin_update_action_type(
    code: int,
    payload: MonitoringActionTypeUpdate,
    _: User = Depends(require_root),
) -> MonitoringActionType:
    doc = await get_action_type_or_404(code, must_be_active=False)
    data = payload.model_dump(exclude_unset=True)
    if "labels" in data and data["labels"] is not None:
        merged = dict(doc.labels)
        for lang, labels in data["labels"].items():
            merged[lang] = (
                labels
                if isinstance(labels, ActionTypeLabels)
                else ActionTypeLabels(**labels)
            )
        doc.labels = merged
        data.pop("labels")
    for key, value in data.items():
        setattr(doc, key, value)
    await doc.save()
    return doc


@router.delete("/types/{code}", status_code=status.HTTP_204_NO_CONTENT)
async def admin_deactivate_action_type(
    code: int, _: User = Depends(require_root)
) -> Response:
    doc = await get_action_type_or_404(code, must_be_active=False)
    doc.is_active = False
    await doc.save()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("", response_model=list[MonitoringSessionActionOut])
async def list_session_actions(
    session_id: PydanticObjectId,
    patient_id: PydanticObjectId | None = None,
    skip: int = 0,
    limit: int = Query(500, le=2000),
    _: User = Depends(get_current_user),
) -> list[MonitoringSessionAction]:
    await require_session(session_id, patient_id=patient_id)
    conditions = [MonitoringSessionAction.session_id == session_id]
    if patient_id is not None:
        conditions.append(MonitoringSessionAction.patient_id == patient_id)
    return (
        await MonitoringSessionAction.find(*conditions)
        .sort(+MonitoringSessionAction.started_at)
        .skip(skip)
        .limit(limit)
        .to_list()
    )


@router.post(
    "",
    response_model=MonitoringSessionActionOut,
    status_code=status.HTTP_201_CREATED,
)
async def create_session_action(
    payload: MonitoringSessionActionCreate,
    actor: User = Depends(require_staff),
) -> MonitoringSessionAction:
    session = await require_session(
        payload.session_id,
        patient_id=payload.patient_id,
        node_id=payload.node_id,
    )
    await get_action_type_or_404(payload.action_type_id)
    doc = MonitoringSessionAction(
        session_id=session.id,
        patient_id=session.patient_id,
        node_id=payload.node_id or session.node_id,
        action_type_code=payload.action_type_id,
        started_at=ensure_utc(payload.started_at),
        ended_at=ensure_utc(payload.ended_at) if payload.ended_at else None,
        comments=payload.comments,
        recorded_by=actor.id,
    )
    await doc.insert()
    return doc


@router.get("/{action_id}", response_model=MonitoringSessionActionOut)
async def get_session_action(
    action_id: PydanticObjectId, _: User = Depends(get_current_user)
) -> MonitoringSessionAction:
    doc = await MonitoringSessionAction.get(action_id)
    if doc is None:
        raise HTTPException(status_code=404, detail="Session action not found")
    return doc


@router.patch("/{action_id}", response_model=MonitoringSessionActionOut)
async def update_session_action(
    action_id: PydanticObjectId,
    payload: MonitoringSessionActionUpdate,
    _: User = Depends(require_staff),
) -> MonitoringSessionAction:
    doc = await MonitoringSessionAction.get(action_id)
    if doc is None:
        raise HTTPException(status_code=404, detail="Session action not found")
    data = payload.model_dump(exclude_unset=True)
    if "action_type_id" in data:
        code = data.pop("action_type_id")
        await get_action_type_or_404(code)
        doc.action_type_code = code
    started = ensure_utc(
        data["started_at"] if "started_at" in data else doc.started_at
    )
    ended_raw = data["ended_at"] if "ended_at" in data else doc.ended_at
    ended = ensure_utc(ended_raw) if ended_raw is not None else None
    if ended is not None and ended < started:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="ended_at must be after started_at",
        )
    if "started_at" in data:
        doc.started_at = started
    if "ended_at" in data:
        doc.ended_at = ended
    if "comments" in data:
        doc.comments = data["comments"]
    doc.updated_at = utcnow()
    await doc.save()
    return doc


@router.delete("/{action_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_session_action(
    action_id: PydanticObjectId, _: User = Depends(require_staff)
) -> Response:
    doc = await MonitoringSessionAction.get(action_id)
    if doc is None:
        raise HTTPException(status_code=404, detail="Session action not found")
    await doc.delete()
    return Response(status_code=status.HTTP_204_NO_CONTENT)