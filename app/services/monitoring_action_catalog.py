"""Catálogo de tipos de acción: seed y localización."""

from __future__ import annotations

import json
import logging
from pathlib import Path

from fastapi import HTTPException, status

from app.models.monitoring_action_type import ActionTypeLabels, MonitoringActionType

logger = logging.getLogger("nilo.monitoring_actions")

_DEFAULT_LANG = "es"
_FALLBACK_LANGS = ("es", "en")
_SEED_PATH = Path(__file__).resolve().parent.parent / "data" / "monitoring_action_types_seed.json"


def normalize_lang(lang: str | None) -> str:
    if not lang:
        return _DEFAULT_LANG
    return lang.strip().lower().split("-")[0] or _DEFAULT_LANG


def localize_type(doc: MonitoringActionType, lang: str) -> dict:
    labels = doc.labels
    chosen: ActionTypeLabels | None = None
    for key in (lang, *_FALLBACK_LANGS):
        if key in labels:
            chosen = labels[key]
            break
    if chosen is None and labels:
        chosen = next(iter(labels.values()))
    if chosen is None:
        chosen = ActionTypeLabels(name=str(doc.code), description="")
    return {
        "id": doc.code,
        "name": chosen.name,
        "description": chosen.description,
        "is_other": doc.is_other,
        "is_active": doc.is_active,
    }


async def get_action_type_or_404(code: int, *, must_be_active: bool = True) -> MonitoringActionType:
    doc = await MonitoringActionType.find_one(MonitoringActionType.code == code)
    if doc is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Action type {code} not found",
        )
    if must_be_active and not doc.is_active:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Action type {code} is not active",
        )
    return doc


async def seed_monitoring_action_types() -> None:
    if not _SEED_PATH.is_file():
        logger.warning("Monitoring action seed file missing: %s", _SEED_PATH)
        return
    raw = json.loads(_SEED_PATH.read_text(encoding="utf-8"))
    inserted = 0
    for item in raw:
        code = int(item["code"])
        existing = await MonitoringActionType.find_one(MonitoringActionType.code == code)
        labels = {
            lang: ActionTypeLabels(**text)
            for lang, text in item["labels"].items()
        }
        if existing is None:
            await MonitoringActionType(
                code=code,
                labels=labels,
                is_active=True,
                is_other=bool(item.get("is_other", False)),
            ).insert()
            inserted += 1
        else:
            # Rellena idiomas faltantes sin pisar nombres ya editados en admin.
            updated = False
            for lang, label in labels.items():
                if lang not in existing.labels:
                    existing.labels[lang] = label
                    updated = True
            if updated:
                await existing.save()
    if inserted:
        logger.info("Seeded %d monitoring action types", inserted)