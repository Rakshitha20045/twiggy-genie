"""Resolve single-item catalog requests without relying on example intents."""
import re

import commerce as c

COUNT_WORDS = dict(zip(
    ("one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten"),
    range(1, 11),
))
MEALS = {"food", "meal", "lunch", "dinner", "breakfast", "snack", "something"}
GENERIC_WORDS = set("""
please could can would you me i my want get order add bring like need have some a an the for one two
three four five six seven eight nine ten person people serving portion side light small quick simple
healthy vegetarian veg jain eggetarian nonveg ovo eggless shakahari spice spicy heat low mild mildly
medium moderate hot extra very really less too no not peanut groundnut nut tree almond cashew walnut
hazelnut pistachio dairy milk egg wheat gluten soy soya soybean shellfish prawn shrimp crab free
without avoid exclude allergic allergy am and or to keep hold eat budget maximum minimum limit cap
spend spending under below within up at most least more than tops inr rs rupee arrive arrived arrives
delivery delivered deliver eta in by within minute min hour hr h m half of is that it okay fine allowed
""".split()) | MEALS
ACTIONS = re.compile(r"^(?:can you |could you |please )*(?:order|get me|add|bring me|i would like|i'd like|i want)\b")
SUGGESTION = re.compile(r"^(?:please |can you |could you )*(?:recommend|suggest|show me|what|find me|any)\b")
NEGATION = re.compile(r"\b(?:don't|do not|not looking to|do nothing|no need to)\s+(?:order|add|buy|get)\b")


def tokens(text):
    def singular(word):
        if len(word) > 4 and word.endswith("ies"):
            return word[:-3] + "y"
        if len(word) > 3 and word.endswith("s") and not word.endswith(("ss", "us")):
            return word[:-1]
        return word
    return [singular(word) for word in re.findall(r"\w+", text.casefold())]


def phrase(text):
    return " ".join(tokens(text))


def alias(name):
    return phrase(name.split(" (")[0])


DISH_NAMES = {alias(d["name"]) for d in c.DISHES.values() if len(alias(d["name"])) >= 4}
def unique_dish_suffixes(names):
    options = {}
    for name in names:
        words = name.split()
        for i in range(1, len(words) - 1):
            suffix = " ".join(words[i:])
            options.setdefault(suffix, set()).add(name)
    return {suffix: next(iter(full)) for suffix, full in options.items() if len(full) == 1}


DISH_SUFFIXES = unique_dish_suffixes(DISH_NAMES)
RESTAURANT_NAMES = {phrase(r["name"]) for r in c.RESTAURANTS.values()}
CUISINES = {phrase(r["cuisine"]) for r in c.RESTAURANTS.values()}


def named_matches(text, names):
    text = " " + phrase(text) + " "
    found = {name for name in names if f" {name} " in text}
    return sorted(name for name in found if not any(f" {name} " in f" {other} "
                                                   for other in found if other != name))


def requested_quantity(text):
    count = r"([0-9]{1,3}|one|two|three|four|five|six|seven|eight|nine|ten)"
    action = ACTIONS.match(text)
    if action:
        count_start = re.match(rf"\s+{count}\b", text[action.end():])
        if count_start and not re.match(r"\s*(?:for|rupees?|inr|mins?|minutes?)\b", text[action.end()+count_start.end():]):
            value = count_start[1]
            return COUNT_WORDS.get(value, int(value) if value.isdigit() else 1)
    for pattern in (
                    rf"\bfor\s+{count}\s*(?:people|servings|portions)?[.!?]*$",
                    rf"\b{count}\s+(?:servings?|portions?)\s+of\b"):
        match = re.search(pattern, text)
        if match:
            return COUNT_WORDS.get(match[1], int(match[1]) if match[1].isdigit() else 1)
    return 1


def identify(text):
    text = text.casefold()
    dish_ids = set(re.findall(r"\bd\d{4}\b", text))
    names = named_matches(text, DISH_NAMES)
    if not dish_ids and not names:
        names = sorted({DISH_SUFFIXES[suffix] for suffix in named_matches(text, DISH_SUFFIXES)})
    if not dish_ids and not names:
        # A request for a specific place has to match a real catalog entry.
        place = re.search(r"\bfrom\s+([^,;.!?]+)", text)
        restaurants = named_matches(place[1] if place else text, RESTAURANT_NAMES)
        if place and not restaurants:
            return [], [], [], [], True
    else:
        restaurants = named_matches(text, RESTAURANT_NAMES)
    return dish_ids, names, restaurants, named_matches(text, CUISINES), False


def candidates(user, text, rules, limit=None):
    ids, names, restaurants, cuisines, unknown_place = identify(text)
    if unknown_place or len(ids) > 1 or (not ids and len(names) > 1):
        return []
    variant = re.search(r"\((small|regular|large|special|combo|jumbo)\)", text) if names and not ids else None
    rows = []
    for dish in c.DISHES.values():
        restaurant = c.RESTAURANTS[dish["restaurant_id"]]
        if not restaurant["is_open"] or restaurant["city"] != user["city"]:
            continue
        if ids and dish["id"].casefold() not in ids:
            continue
        if not ids and names and alias(dish["name"]) not in names:
            continue
        if variant and f"({variant[1]})" not in dish["name"].casefold():
            continue
        if restaurants and phrase(restaurant["name"]) not in restaurants:
            continue
        if cuisines and not restaurants and phrase(restaurant["cuisine"]) not in cuisines and not names:
            continue
        if c.matches(user, dish, rules):
            rows.append({**dish, "eta": c.eta(user, dish), "restaurant": restaurant["name"]})
    if limit is not None:
        rows = [dish for dish in rows if dish["price"] <= limit]
    light = bool(re.search(r"\blight\b|\bsmall portion\b", text))
    return sorted(rows, key=lambda d: (
        (bool(re.search(r"\b(?:large|jumbo|combo)\b", d["name"], re.I)), d["prep_minutes"]) if light else (),
        -d["rating"], d["eta"], d["price"], d["id"],
    ))


def read_only_request(text):
    text = text.casefold().replace("’", "'")
    return bool(NEGATION.search(text) or SUGGESTION.match(text))


def local_plan(user, text, cart, rules):
    if cart["items"]:
        return None
    text = " ".join(text.casefold().split())
    if (read_only_request(text)
            or re.search(r"\b(?:extra toppings?|add extra|double the|on the side|substitute)\b", text)):
        return None
    ids, names, places, cuisines, unknown_place = identify(text)
    if len(ids) > 1 or (not ids and len(names) > 1):
        return None
    has_action = bool(ACTIONS.match(text))
    generic_meal = bool(set(tokens(text)) & MEALS and rules.get("diet"))
    constrained_category = bool(cuisines and rules and "?" not in text)
    named_request = bool((ids or names) and (text.rstrip(".!?").endswith(" please") or requested_quantity(text) > 1))
    if not (has_action or named_request or generic_meal or constrained_category or re.search(r"\bfood\b", text) and rules.get("diet")):
        return None
    if not any((ids, names, places, cuisines, unknown_place, set(tokens(text)) & MEALS)):
        return None
    if not any((ids, names, places, cuisines, unknown_place, rules)):
        return None
    # Delegate unfamiliar qualifiers rather than silently dropping them.
    if not any((ids, names, places, cuisines, unknown_place)):
        qualifiers = {word for word in tokens(text) if word.isalpha()} - GENERIC_WORDS
        if qualifiers:
            return None
    qty = requested_quantity(text)
    if not 1 <= qty <= 20:
        return {"reason": "quantity_limit", "text": "I can add between 1 and 20 servings per dish. How many would you like?"}
    stock = candidates(user, text, rules)
    if not stock:
        exact = bool(ids or names or unknown_place)
        text = f"No open restaurant in {user['city']} has a matching dish for this request."
        if cuisines and not exact and not places:
            alternatives = candidates(user, "", rules, cart["spending_limit"] // qty)
            if alternatives:
                dish = alternatives[0]
                return {"reason": "no_matching_inventory",
                        "text": text + f" As an alternative, you could try {dish['name']} from {dish['restaurant']} for ₹{dish['price']} each."}
        return {"reason": "no_exact_inventory" if exact else "no_matching_inventory",
                "text": text + " Would you like a different dish?"}
    ceiling = cart["spending_limit"]
    affordable = [d for d in stock if d["price"] * qty <= ceiling]
    if not affordable:
        total = min(d["price"] for d in stock) * qty
        return {"reason": "budget_quote",
                "text": f"{qty} servings start at ₹{total}, above your ₹{ceiling} limit. Would you like fewer servings or to review your budget?"}
    return {"reason": "catalog_match", "dish": affordable[0], "quantity": qty}
