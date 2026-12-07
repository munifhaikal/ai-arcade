"""Structured Pydantic output shapes for Fridge Wars agents."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


IngredientStation = Literal["fridge", "produce", "pantry", "leftovers"]


class StationClassification(BaseModel):
    station: IngredientStation | None


class StationCheckRequest(BaseModel):
    station: IngredientStation
    ingredient: str = Field(min_length=2, max_length=64)


class StationCheckResult(BaseModel):
    ingredient: str
    suggested_station: IngredientStation | None
    outcome: Literal["accepted", "wrong_station", "not_food", "unrecognized"]


class PantryReport(BaseModel):
    usable: list[str]
    rejected: list[str] = Field(default_factory=list)


class Recipe(BaseModel):
    title: str
    ingredients: list[str]
    steps: list[str]


class Nutrition(BaseModel):
    calories_per_serving: int = Field(ge=0)
    tip: str
    allergens_noted: list[str] = Field(default_factory=list)


class Verdict(BaseModel):
    score: int = Field(ge=1, le=10)
    comment: str
    improvement: str
