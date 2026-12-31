"""Direct Azure provider used only by the legacy Functions host."""
import os

from openai import AzureOpenAI, OpenAIError
from ai import completions

client = AzureOpenAI(
    api_key=os.environ["AZURE_OPENAI_API_KEY"],
    api_version=os.environ["AZURE_OPENAI_API_VERSION"],
    azure_endpoint=os.environ["AZURE_OPENAI_ENDPOINT"]
) if all(os.getenv(key) for key in (
    "AZURE_OPENAI_API_KEY", "AZURE_OPENAI_API_VERSION", "AZURE_OPENAI_ENDPOINT"
)) else None


def configured_client():
    if client is None or not os.getenv("AZURE_OPENAI_DEPLOYMENT"):
        raise OpenAIError("AI is not configured")
    return client


def analyze_meal(payload):
    return completions.analyze_meal(configured_client(), os.environ["AZURE_OPENAI_DEPLOYMENT"], payload)


def analyze_photo(image):
    return completions.analyze_photo(configured_client(), os.environ["AZURE_OPENAI_DEPLOYMENT"], image)


def suggest_meal(request, meals, foods):
    return completions.suggest_meal(configured_client(), os.environ["AZURE_OPENAI_DEPLOYMENT"], request, meals, foods)
