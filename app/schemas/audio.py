"""Audio recording schemas."""

from datetime import datetime

from beanie import PydanticObjectId
from pydantic import BaseModel, ConfigDict, Field

from app.models.enums import AudioKind, ProcessingStatus, TranscriptionStatus


class AudioUploadResponse(BaseModel):
    id: PydanticObjectId
    bucket: str
    object_key: str
    upload_url: str
    expires_in: int


class AudioUploadRequest(BaseModel):
    session_id: PydanticObjectId
    patient_id: PydanticObjectId
    node_id: PydanticObjectId | None = Field(
        None,
        description="ObjectId del nodo NILO de origen, si se conoce",
    )
    kind: AudioKind = AudioKind.AMBIENT
    start_ts: datetime
    end_ts: datetime | None = None
    duration_seconds: float | None = None
    format: str = "wav"
    file_extension: str = "wav"


class AudioTranscriptionUpdate(BaseModel):
    """Texto definitivo en Mongo (aceptar o corregir la propuesta de Whisper)."""

    transcription: str = Field(
        description="Texto final; cadena vacía válida si no hay/nota manual",
    )
    transcription_status: TranscriptionStatus = TranscriptionStatus.DONE


class AudioTranscriptionResult(BaseModel):
    """Ad-hoc transcription (multipart file, no Mongo row)."""

    text: str
    language: str | None = None


class AudioOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: PydanticObjectId
    session_id: PydanticObjectId
    patient_id: PydanticObjectId
    node_id: PydanticObjectId | None = None
    kind: AudioKind
    start_ts: datetime
    end_ts: datetime | None = None
    duration_seconds: float | None = None
    bucket: str
    object_key: str
    size_bytes: int | None = None
    format: str | None = None
    status: ProcessingStatus
    transcription: str | None = None
    transcription_status: TranscriptionStatus
