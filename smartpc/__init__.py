from smartpc.compatibility import check_compatibility, check_partial_compatibility
from smartpc.inference import infer
from smartpc.knowledge import load_knowledge, validate_knowledge
from smartpc.models import (
    CompatibilityResult,
    CompatibilityStatus,
    ConsultationResult,
    DerivedRequirements,
    DesktopBuild,
    DeviceRecommendations,
    InferenceStep,
    KnowledgeBase,
    KnowledgeValidationError,
    PredicateCheck,
    PredicateStatus,
    Recommendation,
    UserRequirements,
)
from smartpc.recommendation import recommend_desktops, recommend_laptops
from smartpc.service import consult, validate_user_input

__all__ = [
    "CompatibilityResult",
    "CompatibilityStatus",
    "ConsultationResult",
    "DerivedRequirements",
    "DesktopBuild",
    "DeviceRecommendations",
    "InferenceStep",
    "KnowledgeBase",
    "KnowledgeValidationError",
    "PredicateCheck",
    "PredicateStatus",
    "Recommendation",
    "UserRequirements",
    "check_compatibility",
    "check_partial_compatibility",
    "consult",
    "infer",
    "load_knowledge",
    "recommend_desktops",
    "recommend_laptops",
    "validate_knowledge",
    "validate_user_input",
]
