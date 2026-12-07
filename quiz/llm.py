"""Model configuration and deterministic practice bank for Quiz Showdown."""

from __future__ import annotations

import hashlib
import json
import random
import time

import litellm
from google.adk.models.lite_llm import LiteLlm, LiteLLMClient

litellm.drop_params = True

from quiz.models import Question
from quiz import rules
from shared import arcade, budget, fake_model, recorder, tracing

_BUDGET_ERRORS = (budget.BudgetExceeded, budget.BudgetUnavailable)
FAKE_OUTPUT_ESTIMATE = 64


class BudgetedLiteLLMClient(LiteLLMClient):
    """ADK sends every provider request through `llm_client.acompletion`: the writer, each of the five
    parallel panel members, and any ADK-level retry. Each one is reserved before it is sent."""

    async def acompletion(self, model, messages, tools, **kwargs):
        if not budget.current_player():
            return await super().acompletion(model, messages, tools, **kwargs)
        estimate = budget.estimate_tokens(
            json.dumps(messages, default=str),
            max_output=kwargs.get("max_tokens") or kwargs.get("max_completion_tokens"),
        )
        started = time.time()
        with budget.model_call("quiz", "adk", estimate) as call:
            response = await super().acompletion(model, messages, tools, **kwargs)
            if not kwargs.get("stream"):
                usage = getattr(response, "usage", None)
                call.actual = budget.usage_total(
                    getattr(usage, "prompt_tokens", 0), getattr(usage, "completion_tokens", 0)
                )
        if not kwargs.get("stream"):
            try:
                reply = response.choices[0].message.content
            except (AttributeError, IndexError):
                reply = ""
            # The writer's reply holds the answer key; tracing.redact hides every "correct" value.
            tracing.capture_io(
                "quiz", "adk", request_id=budget.current_request_id(), model=str(model),
                prompt=messages, reply=reply, started=started, ended=time.time(),
            )
        return response

DEFAULT_TIMEOUT_SECONDS = 30.0

FAKE_QUESTIONS: list[dict] = [
    {
        "question": "At standard sea-level pressure, at what temperature does pure water boil?",
        "options": [
            "90 degrees Celsius",
            "100 degrees Celsius",
            "110 degrees Celsius",
            "120 degrees Celsius",
        ],
        "correct": 1,
    },
    {
        "question": "Which planet in our solar system is known for its prominent icy ring system?",
        "options": ["Mars", "Venus", "Saturn", "Mercury"],
        "correct": 2,
    },
    {
        "question": "Which chemical element has the symbol Fe on the periodic table?",
        "options": ["Fluorine", "Iron", "Fermium", "Francium"],
        "correct": 1,
    },
    {
        "question": "What gas do plants primarily absorb from the air for photosynthesis?",
        "options": ["Carbon dioxide", "Nitrogen", "Argon", "Neon"],
        "correct": 0,
    },
    {
        "question": "How many bones are in the typical adult human body?",
        "options": ["106", "156", "206", "256"],
        "correct": 2,
    },
    {"question": "Which organ pumps blood through the human body?", "options": ["Liver", "Heart", "Lungs", "Kidneys"], "correct": 1},
    {"question": "What instrument measures air pressure?", "options": ["Thermometer", "Anemometer", "Barometer", "Hygrometer"], "correct": 2},
    {"question": "Which part of a cell contains most of its DNA?", "options": ["Nucleus", "Cell membrane", "Ribosome", "Vacuole"], "correct": 0},
    {"question": "Which of these materials is a good conductor of electricity?", "options": ["Wood", "Rubber", "Glass", "Copper"], "correct": 3},
    {"question": "What type of rock forms when lava cools and hardens?", "options": ["Sedimentary", "Metamorphic", "Igneous", "Limestone"], "correct": 2},
    {"question": "Which force pulls objects toward the center of Earth?", "options": ["Friction", "Gravity", "Magnetism", "Buoyancy"], "correct": 1},
    {"question": "Which animals breathe through gills throughout their lives?", "options": ["Most fish", "All birds", "Most reptiles", "All mammals"], "correct": 0},
    {"question": "What is the main gas in Earth's atmosphere?", "options": ["Oxygen", "Carbon dioxide", "Hydrogen", "Nitrogen"], "correct": 3},
    {"question": "Which part of a flower normally produces pollen?", "options": ["Petal", "Anther", "Sepal", "Ovary"], "correct": 1},
    {"question": "Which planet is closest to the Sun?", "options": ["Venus", "Earth", "Mercury", "Mars"], "correct": 2},
    {"question": "What type of energy is stored in a stretched rubber band?", "options": ["Elastic potential energy", "Sound energy", "Nuclear energy", "Radiant energy"], "correct": 0},
    {"question": "Which blood cells mainly carry oxygen?", "options": ["White blood cells", "Platelets", "Nerve cells", "Red blood cells"], "correct": 3},
    {"question": "What happens to light as it passes from air into water at an angle?", "options": ["It stops", "It bends", "It becomes sound", "It loses all its energy"], "correct": 1},
    {"question": "What name is given to the change from a solid directly into a gas?", "options": ["Condensation", "Freezing", "Sublimation", "Melting"], "correct": 2},
    {"question": "Which of these is a renewable source of electricity?", "options": ["Wind", "Coal", "Natural gas", "Diesel"], "correct": 0},
    {"question": "What is the unit of electrical current?", "options": ["Ohm", "Watt", "Volt", "Ampere"], "correct": 3},
    {"question": "Which part of the ear vibrates as sound waves reach it?", "options": ["Earlobe", "Eardrum", "Eustachian tube", "Auditory nerve"], "correct": 1},
    {"question": "What causes the Moon's phases as seen from Earth?", "options": ["Cloud cover", "Earth's shadow every night", "Changing views of the sunlit Moon", "Changes in the Moon's shape"], "correct": 2},
    {"question": "Which of these is an example of a chemical change?", "options": ["Iron rusting", "Ice melting", "Water boiling", "Paper being cut"], "correct": 0},
    {"question": "What structure do plants mainly use to absorb water from the soil?", "options": ["Flowers", "Leaves", "Seeds", "Roots"], "correct": 3},
]


class ModelCallError(RuntimeError):
    """Raised when a quiz ADK model call fails or times out."""

    def __init__(
        self, message: str, status: int = 502, code: str = "model_error", retry_after: int | None = None
    ) -> None:
        super().__init__(message)
        self.message = message
        self.status = status
        self.code = code
        self.retry_after = retry_after

    @classmethod
    def from_budget(cls, err: budget.BudgetExceeded | budget.BudgetUnavailable) -> "ModelCallError":
        return cls(err.message, status=err.status, code=err.code, retry_after=err.retry_after)


def get_model():
    """Return an ADK-compatible model handle (placeholder in fake mode, LiteLlm/Gemini in real)."""
    if arcade.is_fake():
        return "gemini-2.5-flash"

    cfg = arcade.validate_llm_settings()
    model_name = cfg["LLM_MODEL"].strip()
    return LiteLlm(
        model=f"openai/{model_name.removeprefix('openai/')}",
        api_key=cfg["LLM_API_KEY"],
        api_base=arcade.model_base_url(cfg["LLM_PROVIDER"], cfg["LLM_BASE_URL"]),
        llm_client=BudgetedLiteLLMClient(),
    )


def fake_question(
    topic: str,
    round_num: int,
    *,
    avoid_questions: tuple[str, ...] = (),
    seed: str = "",
    run_id: str = "",
    request_id: str = "",
    player_id: str = "",
    run: int = 0,
) -> Question:
    """Return a deterministic trivia Question for fake mode and record the call."""
    started = time.time()
    arcade.validate_llm_settings()
    try:
        with budget.model_call("quiz", "question_writer", len(topic.split()) + 16 + FAKE_OUTPUT_ESTIMATE) as call:
            q = _fake_question_pick(topic, round_num, avoid_questions, seed)
            in_tok = max(1, len(topic.split()) + 16)
            out_tok = max(1, len(q.model_dump_json().split()))
            call.actual = in_tok + out_tok
    except _BUDGET_ERRORS as exc:
        raise ModelCallError.from_budget(exc) from exc
    recorder.record(
        "quiz",
        "question_writer",
        started,
        in_tok,
        out_tok,
        "fake",
        outcome="ok",
        retries=0,
        run=run,
        run_id=run_id,
        request_id=request_id,
        player_id=player_id,
        service="quiz",
    )
    tracing.capture_io(
        "quiz", "question_writer", request_id=request_id, model="fake",
        prompt={"topic": topic, "round": round_num, "avoid_questions": list(avoid_questions)},
        reply=q.model_dump_json(), started=started, ended=time.time(),
    )
    return q


def _fake_question_pick(topic: str, round_num: int, avoid_questions: tuple[str, ...], seed: str) -> Question:
    start = random.Random(seed).randrange(len(FAKE_QUESTIONS)) if seed else 0
    offset = (start + max(1, round_num) - 1) % len(FAKE_QUESTIONS)
    template = next(
        (
            item for item in FAKE_QUESTIONS[offset:] + FAKE_QUESTIONS[:offset]
            if not rules.question_is_repeat(item["question"], avoid_questions)
        ),
        None,
    )
    if template is None:
        raise ModelCallError(
            "The quiz couldn’t find a fresh practice question. Try again.",
            code="question_generation_failed",
        )
    return Question(
        question=f"[{topic}] {template['question']}",
        options=list(template["options"]),
        correct=int(template["correct"]),
    )


def fake_panel_step(
    step: str,
    public_payload: dict,
    *,
    run_id: str = "",
    request_id: str = "",
    player_id: str = "",
    run: int = 0,
) -> str:
    """Return a deterministic panel-member JSON output from public round data only."""
    if "correct" in public_payload:
        raise AssertionError("Answer key leaked into panel payload!")

    started = time.time()
    arcade.validate_llm_settings()
    in_tok = max(1, len(json.dumps(public_payload).split()) + 10)
    try:
        with budget.model_call("quiz", step, in_tok + FAKE_OUTPUT_ESTIMATE) as call:
            reply = _fake_panel_reply(step, public_payload)
            call.actual = in_tok + max(1, len(reply.split()))
    except _BUDGET_ERRORS as exc:
        raise ModelCallError.from_budget(exc) from exc
    out_tok = max(1, len(reply.split()))
    recorder.record(
        "quiz",
        step,
        started,
        in_tok,
        out_tok,
        "fake",
        outcome="ok",
        retries=0,
        run=run,
        run_id=run_id,
        request_id=request_id,
        player_id=player_id,
        service="quiz",
    )
    tracing.capture_io(
        "quiz", step, request_id=request_id, model="fake",
        prompt=public_payload, reply=reply, started=started, ended=time.time(),
    )
    return reply


def _fake_panel_reply(step: str, public_payload: dict) -> str:
    options = list(public_payload.get("options", []))
    if step == "fact_checker":
        reply = json.dumps({"valid": True, "line": "Question and four distinct options verified."})
    elif step == "host":
        reply = fake_model.fake_reply("quiz", step="host")
    elif step == "rookie":
        reply = json.dumps({"choice": 0, "reason": "Going with the first option on instinct!"})
    elif step == "professor":
        # The practice professor compares option wording without any answer key.
        most_specific = max(range(len(options)), key=lambda idx: len(options[idx].strip()), default=0)
        reply = json.dumps(
            {
                "choice": most_specific,
                "reason": "This is the most specific option, so I’ll take it as my best guess.",
            }
        )
    elif step == "joker":
        question = str(public_payload.get("question", ""))
        draw = hashlib.blake2s(question.encode("utf-8"), digest_size=1).digest()[0]
        reply = json.dumps({
            "choice": draw % len(options) if options else 0,
            "reason": "That one has the best delivery. I hope the fact checker agrees!",
        })
    else:
        reply = fake_model.fake_reply("quiz")
    return reply
