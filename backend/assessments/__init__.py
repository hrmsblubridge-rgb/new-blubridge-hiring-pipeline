"""Online Test & Assessment Module (BluBridge).

Fully isolated from the existing hiring pipeline. Uses only new `at_*`
collections. No screen/camera recording. Development-only (gated behind the
ASSESSMENTS_ENABLED feature flag).
"""
from .common import (
    init_assessments,
    ensure_assess_indexes,
    start_sweeper,
    ASSESSMENTS_ENABLED,
)
from .admin import admin_router
from .candidate import candidate_router
from . import recording  # noqa: F401  (registers recording routes + R2 provider)
from .recording import RECORDING_ENABLED, recording_status

__all__ = [
    "init_assessments",
    "ensure_assess_indexes",
    "start_sweeper",
    "ASSESSMENTS_ENABLED",
    "RECORDING_ENABLED",
    "recording_status",
    "admin_router",
    "candidate_router",
]
