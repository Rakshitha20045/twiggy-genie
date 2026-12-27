"""Meal suggestions use Indian local time and the same commerce restrictions."""
from datetime import datetime, timedelta, timezone
import re

from catalog_request import candidates, read_only_request

INDIA = timezone(timedelta(hours=5, minutes=30))
MEALS = {
    "breakfast": ("idli", "upma", "dosa", "paratha", "medu vada"),
    "lunch": ("thali", "khichdi", "rice", "bowl", "biryani", "salad", "dal"),
    "evening snack": ("chaat", "dabeli", "puri", "chikki", "roll", "vada pav", "fish fry"),
    "dinner": ("thali", "biryani", "khichdi", "dal", "paneer butter masala", "butter chicken", "crab masala", "rogan josh", "noodles", "bowl"),
}


def local_hour(now=None):
    now = now or datetime.now(timezone.utc)
    if now.utcoffset() is None:
        raise ValueError("Use a timezone-aware instant.")
    return now.astimezone(INDIA).hour


def meal_period(now=None):
    hour = local_hour(now)
    if 5 <= hour < 11:
        return "breakfast"
    if 11 <= hour < 16:
        return "lunch"
    if 16 <= hour < 19:
        return "evening snack"
    return "dinner"


def timed_suggestion(user, text, cart, rules, now=None):
    if not read_only_request(text):
        return None
    explicit = re.search(r"\b(breakfast|lunch|(?:evening )?snacks?|dinner)\b", text, re.I)
    if not explicit and not re.search(r"\b(?:eat now|eat today|food now|meal now|meal today|something now|time of day|right now)\b", text, re.I):
        return None
    meal = explicit[1].casefold() if explicit else meal_period(now)
    if "snack" in meal:
        meal = "evening snack"
    remaining = max(0, cart["spending_limit"] - cart["total"])
    matches = [dish for dish in candidates(user, text, rules, remaining)
               if any(tag in dish["name"].casefold() for tag in MEALS[meal])]
    if not matches:
        return f"I couldn’t find an available {meal} option within your budget and restrictions."
    dish = matches[0]
    return f"For {meal}, try {dish['name']} from {dish['restaurant']} for ₹{dish['price']}, with an estimated delivery time of {dish['eta']} minutes."
