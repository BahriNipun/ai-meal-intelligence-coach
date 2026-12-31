from typing import Literal
from uuid import UUID

from pydantic import BaseModel

from models.payload import FoodEstimate, MealAnalysis, MealSuggestion


class Error(BaseModel):
    error: str


class Profile(BaseModel):
    id: UUID
    email: str | None
    display_name: str | None
    created_at: str


class Registration(BaseModel):
    email: str
    Result: str


class Patterns(BaseModel):
    avgImpactScore: float | None
    highImpactCount: int
    recentAvgImpact: float | None
    mealTypeImpact: dict[str, float]


class Baseline(BaseModel):
    mealType: str | None
    count: int
    average: float | None
    comparison: str | None


class Trend(BaseModel):
    recentAverage: float
    earlierAverage: float
    direction: str


class Coaching(BaseModel):
    reason: str
    nextStep: str
    currentScore: float
    scaleMax: int
    baseline: Baseline
    trend: Trend | None
    disclaimer: str


class StoredMacros(BaseModel):
    protein: str | None
    carbs: str | None
    fat: str | None
    calories: str | None = None
    fibre: str | None = None


class StoredAnalysis(BaseModel):
    macros: StoredMacros
    impactScore: int | None = None
    glycemicImpact: str
    predictedSpike: str | None
    foods: list[FoodEstimate]
    suggestions: list[str]


class Meal(BaseModel):
    mealId: UUID
    userId: UUID
    meal: str
    mealType: str | None
    timestamp: str
    analysis: StoredAnalysis | None
    patterns: Patterns | None
    insights: list[str]
    coaching: Coaching | None
    status: Literal["completed", "analysis_unavailable", "processing_incomplete"]
    issue: str | None = None


class History(BaseModel):
    meals: list[Meal]
    hasMore: bool


class Food(BaseModel):
    name: str
    mealCount: int
    averageImpact: float
    lastUpdated: str | None


class Foods(BaseModel):
    userId: UUID
    foods: list[Food]


class Suggestion(BaseModel):
    userId: UUID
    suggestion: MealSuggestion
    mealCount: int
    foodCount: int


class Photo(BaseModel):
    mealText: str
    analysis: MealAnalysis


class Measurement(BaseModel):
    id: UUID
    mealId: UUID | None
    context: str
    recordedAt: str
    value: float
    unit: Literal["mg/dL"]


class Measurements(BaseModel):
    userId: UUID
    readings: list[Measurement]
    hasMore: bool
