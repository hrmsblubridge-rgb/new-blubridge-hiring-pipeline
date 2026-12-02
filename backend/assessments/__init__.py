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

__all__ = [
    "init_assessments",
    "ensure_assess_indexes",
    "start_sweeper",
    "ASSESSMENTS_ENABLED",
    "admin_router",
    "candidate_router",
]
