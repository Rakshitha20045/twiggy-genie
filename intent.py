"""Parse explicit order constraints into values enforced by commerce."""
import re
from decimal import Decimal

ALLERGENS = (
    r"peanuts?", r"ground[ -]?nuts?", r"dairy", r"milk", r"eggs?", r"gluten", r"wheat",
    r"soy(?:a|beans?)?", r"shellfish", r"prawns?", r"shrimps?", r"crabs?",
    r"tree[ _-]?nuts?", r"nuts?", r"almonds?", r"cashews?", r"walnuts?", r"hazelnuts?", r"pistachios?",
)
ALLERGEN_PATTERN = "|".join(ALLERGENS)
NUMBER = r"\d+(?:,\d+)*(?:\.\d{1,2})?"
MONEY = rf"(?:₹|\brs\.?\s*|\binr\s*)?\s*(?P<amount>{NUMBER})(?:\s*(?P<thousands>k)\b)?(?:\s*(?:rupees?|inr)\b)?"
LIMIT = r"(?:under|below|less than|up to|within|at most|no more than|not more than|maximum|max|ceiling|cap)"
DURATION = r"(?P<hours>\d+(?:\.\d+)?)\s*(?:hours?|hrs?|h)\b(?:\s*(?:and\s*)?(?P<extra>\d+)\s*(?:minutes?|mins?|m)\b)?|(?P<minutes>\d+)\s*[- ]?\s*(?:minutes?|mins?|m)\b"


def parse_request(text):
    text = text.casefold().replace("’", "'")
    rules = {}
    durations = []
    for match in re.finditer(DURATION, text):
        prefix = text[max(0, match.start() - 55):match.start()]
        suffix = text[match.end():match.end() + 12]
        if (re.search(r"\b(?:arriv\w*|deliver\w*|eta|within|under|less than|up to|in|by|takes?)\b", prefix)
                or re.match(r"\s*(?:or less|mein|max)\b", suffix)):
            duration = int(Decimal(match["hours"] or 0) * 60) + int(match["extra"] or match["minutes"] or 0)
            durations.append(max(0, duration - int(bool(re.search(r"\b(?:under|less than)\s*$", prefix)))))
    if re.search(r"\b(?:within|in|under)\s+(?:half an hour|half hour)\b", text):
        durations.append(30)
    if durations:
        rules["max_eta"] = min(durations)

    budgets = []
    prefixes = (
        rf"\b(?P<strict>under|below|less than)\s*{MONEY}",
        rf"\b(?:{LIMIT}|budget(?:\s+(?:of|is))?|(?:can|want to|will)\s+spend|spending limit(?: is)?)\s*[:=]?\s*{MONEY}",
    )
    for pattern in prefixes:
        for match in re.finditer(pattern, text):
            end = match.end()
            if re.match(r"\s*[- ]?\s*(?:hours?|hrs?|h|minutes?|mins?|m)\b", text[end:]):
                continue
            if re.search(r"\bspice(?: level)?\s*$", text[:match.start()]):
                continue
            # A comparison must not consume a prefix of a decimal or a duration.
            if end < len(text) and (text[end].isdigit() or text[end] in ".,") and re.match(r"[.,]?\d", text[end:]):
                continue
            amount = Decimal(match["amount"].replace(",", ""))
            if match["thousands"]:
                amount *= 1000
            strict = bool(match.groupdict().get("strict"))
            budgets.append(max(0, int(amount) - int(strict and amount == int(amount))))
    for match in re.finditer(rf"(?:\bi have\s+{MONEY}\s+to spend)", text):
        amount = Decimal(match["amount"].replace(",", "")) * (1000 if match["thousands"] else 1)
        budgets.append(int(amount))
    for match in re.finditer(rf"{MONEY}\s+(?:tops|or less|at the most)\b", text):
        amount = Decimal(match["amount"].replace(",", "")) * (1000 if match["thousands"] else 1)
        budgets.append(int(amount))
    if budgets:
        rules["max_total"] = min(budgets)

    if re.search(r"\bjain\b|\b(?:no|without)\s+(?:onion and garlic|onion or garlic|onions? and garlic|garlic and onions?|root vegetables?)\b", text):
        rules["diet"] = "jain"
    elif re.search(r"(?<!non)(?<!non-)(?<!non )\b(?:vegetarian|veg|shakahari)\b|\b(?:no|without)\s+(?:meat|non[ -]?veg)\b", text):
        rules["diet"] = "veg"
    elif re.search(r"\b(?:eggetarian|ovo[ -]?vegetarian|eggs? (?:are )?(?:ok(?:ay)?|fine|allowed))\b", text):
        rules["diet"] = "eggetarian"
    if re.search(r"\b(?:ovo[ -]?vegetarian|eggetarian|eggs? (?:are )?(?:ok(?:ay)?|fine|allowed))\b", text) and rules.get("diet") != "jain":
        if not re.search(r"\b(?:strict|pure|only)\s+veg|\bveg(?:etarian)? only\b|\bno eggs?\b", text):
            rules["diet"] = "eggetarian"
    unsupported = set(re.findall(r"\b(?:vegan|halal|kosher)\b", text))

    if re.search(r"\b(?:(?:not(?: too)?|no|less|mildly)\s+spicy|mild|low spice|no heat|kam teekha)\b", text):
        rules["spice_max"] = 2
    elif re.search(r"\b(?:extra|very|really)\s+(?:spicy|hot)\b", text):
        rules["spice_min"] = 4
    elif re.search(r"\b(?:medium|moderate)\s+(?:spice|heat|spicy)\b", text):
        rules.update(spice_min=2, spice_max=3)
    elif re.search(r"\b(?:spicy|teekha)\b", text):
        rules["spice_min"] = 3
    level = re.search(r"\b(?:spice|heat)(?: level| rating)?\s*(?:(at most|up to|no more than|at least|minimum|under|above|of)\s+|[:=]\s*)?([1-5])(?:\s*(?:/\s*5|out of 5))?\b", text)
    if level:
        relation, value = level[1], int(level[2])
        if relation in {"at most", "up to", "no more than", "under"}:
            rules.update(spice_max=value - int(relation == "under"))
        elif relation in {"at least", "minimum", "above"}:
            rules.update(spice_min=value + int(relation == "above"))
        else:
            rules.update(spice_min=value, spice_max=value)

    allergies = set(re.findall(rf"\b({ALLERGEN_PATTERN})\s*[- ]?free\b", text))
    if re.search(r"\beggless\b", text):
        allergies.add("egg")
    if re.search(r"\bnon[ -]?dairy\b", text):
        allergies.add("dairy")
    for avoid in re.finditer(rf"\b(?:without|no|avoid|allergic to|allergy to|allergies?\s*[:=]|exclude|hold the|can't eat)\s*((?:{ALLERGEN_PATTERN})(?:\b\s*(?:,\s*(?:and\s+)?|and|&|or)\s*(?:{ALLERGEN_PATTERN}))*)\b", text):
        allergies.update(re.findall(rf"\b(?:{ALLERGEN_PATTERN})\b", avoid[1]))
    for clause in re.finditer(r"\b(?:allergic to|allerg(?:y|ies) to|allergies?\s*[:=]|can't eat)\s+([^.!?;]+)", text):
        raw = re.split(r"\s+(?:please|so|but|for|with|under|within|and keep|and make)\b", clause[1], maxsplit=1)[0]
        for term in re.split(r"\s*(?:,|/|\band\b|\bor\b|&)\s*", raw):
            term = term.strip()
            if term and not re.fullmatch(rf"(?:{ALLERGEN_PATTERN})", term):
                unsupported.add("unverified allergen")
    if allergies.intersection({"nut", "nuts"}):
        allergies.difference_update({"nut", "nuts"})
        allergies.update({"tree_nut", "peanut"})
    if allergies:
        rules["allergens"] = sorted(allergies)
    if unsupported:
        rules["unsupported"] = sorted(unsupported)
    return rules


def clarification(text, items):
    clean = " ".join(re.findall(r"\w+", text.casefold()))
    if clean in {"something nice", "anything", "order food", "something good", "get me food", "surprise me"}:
        return "What kind of food are you in the mood for?"
    if clean.startswith(("make it ", "make that ", "double it", "swap it")) and len(items) != 1:
        return "Which dish should I change?" if items else "Which dish would you like to order?"
    return None
