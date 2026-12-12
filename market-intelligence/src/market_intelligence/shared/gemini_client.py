"""Application Default Credentials-backed Gemini client for Vertex AI."""

from google import genai

from market_intelligence.shared.config import Settings


def create_gemini_client(settings: Settings) -> genai.Client:
    if not settings.project_id or not settings.region:
        raise RuntimeError(
            "GOOGLE_CLOUD_PROJECT and GOOGLE_CLOUD_REGION must be configured."
        )
    return genai.Client(
        vertexai=True,
        project=settings.project_id,
        location=settings.region,
    )
