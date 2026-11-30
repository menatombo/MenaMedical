"""Optional local inference boundary. Nothing in this package can change
assessment state or content approval; it can only return explanatory text."""

from .adapter import (AIAvailability, ExplanationRequest, ExplanationResult, InferenceAdapter,  # noqa: F401
                      UnavailableInferenceAdapter, build_inference_adapter)
