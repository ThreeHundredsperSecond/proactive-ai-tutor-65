"""Проверка одной попытки без доступа к истории и БД."""

from .provider import configured_service
from .service import (
    DiagnosisResult,
    DiagnosisService,
    ModelUnavailable,
    Step,
    TaskReference,
)

__all__ = [
    "DiagnosisResult",
    "DiagnosisService",
    "ModelUnavailable",
    "Step",
    "TaskReference",
    "configured_service",
]
