"""Validate a typed ingredient against the pickup station the player is visiting."""

from kitchen import crew, rules
from kitchen.models import IngredientStation, StationCheckRequest, StationCheckResult
from shared import arcade

STATION_FOODS: dict[IngredientStation, frozenset[str]] = {
    "fridge": frozenset({
        "butter", "chicken", "cheddar", "cheese", "cream", "egg", "eggs", "fish", "ground beef",
        "milk", "prawns", "salmon", "shrimp", "tempeh", "tofu", "turkey", "yogurt", "yoghurt",
    }),
    "produce": frozenset({
        "apple", "avocado", "banana", "basil", "bell pepper", "broccoli", "cabbage", "carrot",
        "carrots", "celery", "chili", "cilantro", "cucumber", "garlic", "ginger", "lemon", "lime",
        "mushroom", "mushrooms", "onion", "orange", "pepper", "potato", "potatoes", "spinach",
        "spring onion", "tomato", "tomatoes", "zucchini",
    }),
    "pantry": frozenset({
        "black beans", "breadcrumbs", "canned tomatoes", "chickpeas", "coconut milk", "flour",
        "lentils", "noodles", "oats", "olive oil", "pasta", "peanut butter", "rice", "salt",
        "sesame", "soy sauce", "sugar", "tinned tuna", "vinegar",
    }),
    "leftovers": frozenset({
        "bread", "cooked chicken", "cooked noodles", "cooked pasta", "cooked rice", "curry",
        "fried rice", "grilled chicken", "mashed potatoes", "pizza", "roast chicken",
        "roasted vegetables", "salad", "sandwich", "soup", "stir fry", "stir-fry",
    }),
}

NON_FOOD = frozenset({
    "battery", "batteries", "bleach", "brick", "bricks", "car", "cars", "cardboard",
    "cell phone", "glass", "laptop", "metal", "mobile phone", "mud", "phone", "phones",
    "plastic", "rock", "rocks", "rubbish", "shoe", "shoes", "soap", "trash", "wood",
})


def check(body: StationCheckRequest, *, request_id: str, player_id: str) -> StationCheckResult:
    ingredient = rules.clean_ingredients([body.ingredient])[0]
    if ingredient in NON_FOOD:
        return StationCheckResult(ingredient=ingredient, suggested_station=None, outcome="not_food")
    lookup = ingredient.removeprefix("leftover ").strip()
    category = next((station for station, foods in STATION_FOODS.items() if lookup in foods), None)
    if category is None:
        if arcade.is_fake():
            return StationCheckResult(ingredient=ingredient, suggested_station=None, outcome="unrecognized")
        category = crew.classify_station(ingredient, request_id=request_id, player_id=player_id).station
    if category is None:
        return StationCheckResult(ingredient=ingredient, suggested_station=None, outcome="not_food")
    return StationCheckResult(
        ingredient=ingredient,
        suggested_station=category,
        outcome="accepted" if category == body.station else "wrong_station",
    )
