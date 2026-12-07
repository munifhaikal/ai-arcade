"""CrewAI Flow orchestrating Fridge Wars inspection, cooking, allergy checks, and redos."""

from __future__ import annotations

from typing import Callable

from crewai.flow.flow import Flow, listen, or_, router, start
from pydantic import BaseModel, Field

from kitchen import crew, rules


class CookState(BaseModel):
    ingredients: list[str] = Field(default_factory=list)
    allergies: list[str] = Field(default_factory=list)
    servings: int = 2
    usable: list[str] = Field(default_factory=list)
    rejected: list[str] = Field(default_factory=list)
    feedback: str = ""
    attempt: int = 0
    rounds: list[dict] = Field(default_factory=list)
    outcome: str = ""
    reason: str = ""
    served: dict | None = None
    best_score: int = 0
    run_id: str = ""
    request_id: str = ""
    player_id: str = ""
    run_num: int = 0


class CookingFlow(Flow[CookState]):
    """Fridge Wars flow enforcing Python-owned allergy checks and a two-redo cap."""

    def __init__(
        self,
        on_progress: Callable[[str, str, CookState], None] | None = None,
        **kwargs,
    ) -> None:
        super().__init__(tracing=False, **kwargs)
        self._on_progress = on_progress

    def _progress(self, status: str, message: str) -> None:
        if self._on_progress is not None:
            self._on_progress(status, message, self.state)

    @start()
    def inspect_pantry(self) -> None:
        self._progress("inspecting", "Inspecting pantry ingredients...")
        report = crew.inspect_pantry(
            self.state.ingredients,
            run_id=self.state.run_id,
            request_id=self.state.request_id,
            player_id=self.state.player_id,
            run_num=self.state.run_num,
        )

        submitted_set = set(self.state.ingredients)
        usable: list[str] = []
        rejected: list[str] = list(report.rejected)

        for item in report.usable:
            norm = " ".join(item.strip().lower().split())
            if norm not in submitted_set:
                continue
            clashes = rules.unsafe(norm, self.state.allergies)
            if clashes:
                rejected.append(norm)
            elif norm not in usable:
                usable.append(norm)

        self.state.usable = usable
        self.state.rejected = rejected

    @listen(or_(inspect_pantry, "redo"))
    def cook(self):
        if not self.state.usable:
            return None

        self.state.attempt += 1
        stage_status = "cooking" if self.state.attempt == 1 else "redo"
        self._progress(
            stage_status,
            f"Cooking dish (attempt {self.state.attempt}/{rules.MAX_ATTEMPTS})...",
        )
        recipe, nutrition = crew.cook(
            self.state.usable,
            self.state.allergies,
            self.state.servings,
            self.state.feedback,
            run_id=self.state.run_id,
            request_id=self.state.request_id,
            player_id=self.state.player_id,
            run_num=self.state.run_num,
        )
        return {"recipe": recipe, "nutrition": nutrition}

    @router(cook)
    def check_and_judge(self, dish) -> str:
        if dish is None:
            self.state.reason = "No usable edible ingredients remained after pantry inspection."
            return "refuse"

        recipe = dish["recipe"]
        nutrition = dish["nutrition"]

        self._progress("reviewing", "Nutritionist checking the recipe and allergies...")
        clashes = rules.unsafe(rules.recipe_text(recipe), self.state.allergies)
        if clashes:
            self.state.rounds.append(
                {
                    "attempt": self.state.attempt,
                    "recipe": recipe.model_dump(),
                    "nutrition": nutrition.model_dump(),
                    "allergy_clashes": clashes,
                    "verdict": None,
                }
            )
            self.state.reason = f"Dish refused by allergen safety check: {', '.join(clashes)}."
            return "refuse"

        self._progress("judging", f"Critic evaluating attempt {self.state.attempt}...")
        verdict = crew.judge(
            recipe,
            run_id=self.state.run_id,
            request_id=self.state.request_id,
            player_id=self.state.player_id,
            run_num=self.state.run_num,
        )
        self.state.rounds.append(
            {
                "attempt": self.state.attempt,
                "recipe": recipe.model_dump(),
                "nutrition": nutrition.model_dump(),
                "allergy_clashes": [],
                "verdict": verdict.model_dump(),
            }
        )
        self.state.best_score = max(self.state.best_score, verdict.score)

        if verdict.score >= rules.PASS_SCORE:
            self.state.served = {
                "recipe": recipe.model_dump(),
                "nutrition": nutrition.model_dump(),
                "verdict": verdict.model_dump(),
            }
            return "serve"

        if self.state.attempt < rules.MAX_ATTEMPTS:
            self.state.feedback = f"{verdict.comment} Improve: {verdict.improvement}".strip()
            self._progress(
                "redo",
                f"Score {verdict.score}/10 below pass mark ({rules.PASS_SCORE}); starting redo...",
            )
            return "redo"

        self.state.reason = (
            f"Dish scored {verdict.score}/10 after {self.state.attempt} attempts "
            f"(pass mark {rules.PASS_SCORE})."
        )
        return "refuse"

    @listen("serve")
    def serve_dish(self) -> None:
        self.state.outcome = "served"
        self._progress("served", "Dish passed inspection and is served!")

    @listen("refuse")
    def refuse_dish(self) -> None:
        self.state.outcome = "refused"
        self.state.served = None
        self._progress("refused", self.state.reason or "Dish was refused.")
