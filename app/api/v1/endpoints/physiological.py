"""Physiological readings endpoints.

Numeric data is stored as timestamped documents (no object storage needed).
Supports single and bulk insert, plus time-range queries per patient.
"""

from datetime import datetime

from beanie import PydanticObjectId
from fastapi import APIRouter, Depends, HTTPException, Query, Response, status

from app.api.deps import get_current_user, require_staff, require_staff_or_node
from app.api.principal import Principal
from app.services.ingestion_scope import enforce_node_scope
from app.models.physiological import PhysiologicalReading
from app.models.user import User
from app.schemas.physiological import PhysiologicalCreate, PhysiologicalOut
from app.services.clinical_delete import delete_physiological_record
from app.services.monitoring_session import require_active_ingestion

router = APIRouter()


@router.post(
    "", response_model=PhysiologicalOut, status_code=status.HTTP_201_CREATED
)
async def create_reading(
    payload: PhysiologicalCreate,
    principal: Principal = Depends(require_staff_or_node),
) -> PhysiologicalReading:
    node_id = enforce_node_scope(principal, payload.node_id)
    await require_active_ingestion(
        session_id=payload.session_id,
        patient_id=payload.patient_id,
        node_id=node_id,
    )
    data = payload.model_dump()
    data["node_id"] = node_id
    reading = PhysiologicalReading(**data)
    await reading.insert()
    return reading


@router.post(
    "/bulk",
    response_model=list[PhysiologicalOut],
    status_code=status.HTTP_201_CREATED,
)
async def create_readings_bulk(
    payload: list[PhysiologicalCreate],
    principal: Principal = Depends(require_staff_or_node),
) -> list[PhysiologicalReading]:
    readings: list[PhysiologicalReading] = []
    for item in payload:
        node_id = enforce_node_scope(principal, item.node_id)
        await require_active_ingestion(
            session_id=item.session_id,
            patient_id=item.patient_id,
            node_id=node_id,
        )
        data = item.model_dump()
        data["node_id"] = node_id
        readings.append(PhysiologicalReading(**data))
    if readings:
        await PhysiologicalReading.insert_many(readings)
    return readings


@router.get("", response_model=list[PhysiologicalOut])
async def list_readings(
    patient_id: PydanticObjectId,
    session_id: PydanticObjectId | None = None,
    node_id: PydanticObjectId | None = None,
    start: datetime | None = None,
    end: datetime | None = None,
    skip: int = 0,
    limit: int = Query(default=1000, le=10000),
    _: User = Depends(get_current_user),
) -> list[PhysiologicalReading]:
    conditions = [PhysiologicalReading.patient_id == patient_id]
    if session_id is not None:
        conditions.append(PhysiologicalReading.session_id == session_id)
    if node_id is not None:
        conditions.append(PhysiologicalReading.node_id == node_id)
    if start is not None:
        conditions.append(PhysiologicalReading.timestamp >= start)
    if end is not None:
        conditions.append(PhysiologicalReading.timestamp <= end)
    return (
        await PhysiologicalReading.find(*conditions)
        .sort(+PhysiologicalReading.timestamp)
        .skip(skip)
        .limit(limit)
        .to_list()
    )


@router.delete(
    "/{reading_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    response_class=Response,
)
async def delete_reading(
    reading_id: PydanticObjectId, _: User = Depends(require_staff)
) -> Response:
    reading = await PhysiologicalReading.get(reading_id)
    if reading is None:
        raise HTTPException(status_code=404, detail="Physiological reading not found")
    await delete_physiological_record(reading)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
