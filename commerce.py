import json, sqlite3, math, time, secrets, hashlib, hmac, os
from pathlib import Path
from contextlib import contextmanager
from postgres_store import PostgresStore, database_url

ROOT = Path(__file__).parent
DB = Path(os.getenv("TWIGGY_DB", ROOT / "twiggy.db"))
RESTAURANTS = {x["id"]: x for x in json.loads((ROOT / "data/restaurants.json").read_text(encoding="utf-8-sig"))}
DISHES = {x["id"]: x for x in json.loads((ROOT / "data/dishes.json").read_text(encoding="utf-8-sig"))}
CENTERS = {"Bengaluru": (12.9716,77.5946), "Mumbai": (19.076,72.8777), "Delhi": (28.6139,77.209), "Hyderabad": (17.385,78.4867), "Chennai": (13.0827,80.2707), "Pune": (18.5204,73.8567)}

SERVICE_RADIUS_KM = 35


def distance_km(point, destination):
    a, b, c, d = map(math.radians, (*point, *destination))
    h = math.sin((a-c)/2)**2 + math.cos(a)*math.cos(c)*math.sin((b-d)/2)**2
    return 6371 * 2 * math.asin(min(1, math.sqrt(h)))


def in_service_area(city, point):
    return distance_km(CENTERS[city], point) <= SERVICE_RADIUS_KM


def delivery_point(city, lat, lng):
    if city not in CENTERS:
        raise ValueError("Choose a supported delivery city.")
    if lat is None and lng is None:
        return CENTERS[city]
    if lat is None or lng is None or not (-90 <= lat <= 90 and -180 <= lng <= 180):
        raise ValueError("Enter both valid delivery coordinates.")
    if not in_service_area(city, (lat, lng)):
        raise ValueError(f"Choose a delivery point within {SERVICE_RADIUS_KM} km of {city} city centre.")
    return lat, lng


@contextmanager
def connect():
    if database_url():
        with PostgresStore.connect(database_url()) as db:
            yield db
        return
    db = sqlite3.connect(DB, timeout=15)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys=ON")
    try:
        with db:
            yield db
    finally:
        db.close()

def begin_write(db, user_id):
    if isinstance(db, PostgresStore):
        db.execute("SELECT id FROM users WHERE id=? FOR UPDATE", (user_id,))
    else:
        db.execute("BEGIN IMMEDIATE")


def init():
    if os.getenv("RENDER") == "true" and not database_url():
        raise RuntimeError("Set DATABASE_URL to enable persistent storage on Render.")
    with connect() as db:
        if isinstance(db, PostgresStore):
            db.initialize()
            return
        db.executescript("""
        CREATE TABLE IF NOT EXISTS users(id INTEGER PRIMARY KEY, email TEXT UNIQUE, password TEXT, token TEXT UNIQUE, diet TEXT, allergens TEXT, city TEXT, budget INTEGER, address TEXT, lat REAL, lng REAL, display_name TEXT);
        CREATE TABLE IF NOT EXISTS cart(user_id INTEGER, dish_id TEXT, qty INTEGER, PRIMARY KEY(user_id,dish_id));
        CREATE TABLE IF NOT EXISTS previews(id TEXT PRIMARY KEY, user_id INTEGER, snapshot TEXT, expires REAL, used INTEGER DEFAULT 0);
        CREATE TABLE IF NOT EXISTS orders(id TEXT PRIMARY KEY, user_id INTEGER, items TEXT, total INTEGER, created REAL, cancelled INTEGER DEFAULT 0);
        CREATE TABLE IF NOT EXISTS high_approvals(preview_id TEXT PRIMARY KEY);
        CREATE TABLE IF NOT EXISTS cart_rules(user_id INTEGER PRIMARY KEY REFERENCES users(id), rules TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS sessions(token_hash TEXT PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id), expires REAL NOT NULL);
        CREATE TRIGGER IF NOT EXISTS cart_owner BEFORE INSERT ON cart
        WHEN NOT EXISTS(SELECT 1 FROM users WHERE id=NEW.user_id)
        BEGIN SELECT RAISE(ABORT, 'Unknown cart owner'); END;
        CREATE TRIGGER IF NOT EXISTS order_owner BEFORE INSERT ON orders
        WHEN NOT EXISTS(SELECT 1 FROM users WHERE id=NEW.user_id)
        BEGIN SELECT RAISE(ABORT, 'Unknown order owner'); END;
        CREATE TRIGGER IF NOT EXISTS preview_owner BEFORE INSERT ON previews
        WHEN NOT EXISTS(SELECT 1 FROM users WHERE id=NEW.user_id)
        BEGIN SELECT RAISE(ABORT, 'Unknown preview owner'); END;
        CREATE TABLE IF NOT EXISTS chats(id INTEGER PRIMARY KEY, user_id INTEGER, role TEXT, content TEXT);
        """)
        # Existing bearers remain valid during migration, but only their hashes are retained.
        db.execute("BEGIN IMMEDIATE")
        user_columns = {row["name"] for row in db.execute("PRAGMA table_info(users)")}
        if "display_name" not in user_columns:
            db.execute("ALTER TABLE users ADD COLUMN display_name TEXT")
        columns = {row["name"] for row in db.execute("PRAGMA table_info(orders)")}
        if "delivery" not in columns:
            db.execute("ALTER TABLE orders ADD COLUMN delivery TEXT")
        for row in db.execute("SELECT id,token FROM users WHERE token IS NOT NULL").fetchall():
            db.execute("INSERT OR IGNORE INTO sessions VALUES(?,?,?)",
                       (token_digest(row["token"]), row["id"], time.time() + 86400))
        db.execute("UPDATE users SET token=NULL WHERE token IS NOT NULL")


def token_digest(token):
    return hashlib.sha256(token.encode()).hexdigest()


def issue_session(db, user_id):
    token = secrets.token_urlsafe(32)
    db.execute("INSERT INTO sessions VALUES(?,?,?)", (token_digest(token), user_id, time.time() + 86400))
    return token


def revoke(token):
    with connect() as db:
        db.execute("DELETE FROM sessions WHERE token_hash=?", (token_digest(token),))


def profile(row):
    d = dict(row)
    d.pop("password", None)
    d.pop("token", None)
    d["allergens"] = json.loads(d["allergens"])
    return d

def create_user(diet="veg", allergens=None, city="Bengaluru", budget=500, email=None, password=None, address="City centre", lat=None, lng=None, display_name=None):
    if diet not in ("veg","jain","eggetarian","nonveg") or city not in CENTERS or budget <= 0:
        raise ValueError("Choose a valid diet, city and budget.")
    if email and (not password or len(password)<8):
        raise ValueError("Use a password of at least 8 characters.")
    encoded = None
    if password:
        salt = secrets.token_hex(16)
        encoded = salt + ":" + hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), 210000).hex()
    lat, lng = delivery_point(city, lat, lng)
    with connect() as db:
        cur = db.execute("INSERT INTO users(email,password,token,diet,allergens,city,budget,address,lat,lng,display_name) VALUES(?,?,?,?,?,?,?,?,?,?,?) RETURNING id", (email,encoded,None,diet,json.dumps(allergens or []),city,budget,address,lat,lng,display_name))
        user_id = cur.fetchone()["id"]
        return issue_session(db, user_id), user_id

def user_for(token):
    with connect() as db:
        row = db.execute(
            "SELECT users.* FROM users JOIN sessions ON users.id=sessions.user_id "
            "WHERE sessions.token_hash=? AND sessions.expires>?",
            (token_digest(token), time.time()),
        ).fetchone()
    if not row: raise ValueError("Sign in to continue.")
    return profile(row)

def delivery_details(user):
    point = user["lat"], user["lng"]
    basis = "delivery_point"
    if point == CENTERS[user["city"]]:
        basis = "city_centre"
    elif not in_service_area(user["city"], point):
        basis = "outside_service_area"
    return {"address": user["address"], "lat": point[0], "lng": point[1], "basis": basis}


def save_delivery(user, address, lat, lng):
    with connect() as db:
        begin_write(db, user["id"])
        current = stored_user(user, db)
        lat, lng = delivery_point(current["city"], lat, lng)
        db.execute("UPDATE users SET address=?,lat=?,lng=? WHERE id=?", (address, lat, lng, user["id"]))
        invalidate(user, db)
        return stored_user(user, db)


def save_profile(user, *, city, address, diet, allergens, budget, lat, lng, display_name=None):
    lat, lng = delivery_point(city, lat, lng)
    with connect() as db:
        begin_write(db, user["id"])
        db.execute(
            "UPDATE users SET city=?,address=?,diet=?,allergens=?,budget=?,lat=?,lng=?,display_name=COALESCE(?,display_name) WHERE id=?",
            (city, address, diet, json.dumps(allergens), budget, lat, lng, display_name, user["id"]),
        )
        updated = stored_user(user, db)
        rules = get_rules(updated, db)
        result = cart(updated, db)
        if result["items"]:
            try:
                validate_cart(updated, result, rules)
            except ValueError as error:
                raise ValueError("Remove conflicting cart items before saving these preferences. " + str(error)) from error
        invalidate(updated, db)
        return updated


def stored_user(user, db):
    return profile(db.execute("SELECT * FROM users WHERE id=?", (user["id"],)).fetchone())


def login(email, password):
    with connect() as db:
        row = db.execute("SELECT * FROM users WHERE email=?", (email,)).fetchone()
    if not row or not row["password"]: raise ValueError("Email or password is incorrect.")
    salt, digest = row["password"].split(":")
    actual = hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), 210000).hex()
    if not hmac.compare_digest(actual,digest): raise ValueError("Email or password is incorrect.")
    with connect() as db:
        return issue_session(db, row["id"])

def norm(value):
    value = str(value).strip().lower().replace("_", " ").replace("-", " ")
    aliases = {
        "peanuts": "peanut", "groundnut": "peanut", "groundnuts": "peanut",
        "eggs": "egg", "tree nuts": "tree nut", "milk": "dairy",
        "soya": "soy", "soybeans": "soy", "prawns": "shellfish",
        "shrimp": "shellfish", "crab": "shellfish", "prawn": "shellfish",
        "wheat": "gluten", "ground nuts": "peanut", "ground nut": "peanut",
        "shrimps": "shellfish", "crabs": "shellfish", "almond": "tree nut", "almonds": "tree nut",
        "cashew": "tree nut", "cashews": "tree nut", "walnut": "tree nut", "walnuts": "tree nut",
        "hazelnut": "tree nut", "hazelnuts": "tree nut", "pistachio": "tree nut", "pistachios": "tree nut",
    }
    return aliases.get(value, value)


KNOWN_ALLERGENS = {norm(value) for dish in DISHES.values() for value in dish["allergens"]}


def unverified_allergens(user):
    return {norm(value) for value in user["allergens"]} - KNOWN_ALLERGENS


def allowed(u,d):
    if unverified_allergens(u):
        return False
    if u["diet"] == "veg" and d["veg_type"] != "veg": return False
    if u["diet"] == "jain" and (d["veg_type"] != "veg" or not d["jain_friendly"]): return False
    if u["diet"] == "eggetarian" and d["veg_type"] not in ("veg","egg"): return False
    return not ({norm(x) for x in u["allergens"]} & {norm(x) for x in d["allergens"]})

def eta(u,d):
    r = RESTAURANTS[d["restaurant_id"]]
    point = (u["lat"], u["lng"])
    if not in_service_area(u["city"], point):
        point = CENTERS[u["city"]]
    km = distance_km(point, (r["lat"], r["lng"]))
    return d["prep_minutes"] + math.ceil(km/18*60) + 5

DIET_ORDER = ("nonveg", "eggetarian", "veg", "jain")


def merge_rules(current, incoming):
    result = dict(current)
    for key, value in incoming.items():
        if value is None:
            continue
        if key == "unsupported":
            result[key] = sorted(set(result.get(key, ())) | set(value))
        elif key == "allergens":
            result[key] = sorted(set(result.get(key, ())) | {norm(x) for x in value})
        elif key == "diet":
            result[key] = max((value, result.get(key, "nonveg")), key=DIET_ORDER.index)
        elif key == "spice_min":
            result[key] = max(value, result.get(key, value))
        else:
            result[key] = min(value, result.get(key, value))
    return result


def get_rules(u, db):
    row = db.execute("SELECT rules FROM cart_rules WHERE user_id=?", (u["id"],)).fetchone()
    return json.loads(row["rules"]) if row else {}


def set_rules(u, incoming, *, override=None, revise_spice=False):
    with connect() as db:
        begin_write(db, u["id"])
        rules = get_rules(u, db)
        current = dict(rules)
        if revise_spice:
            current.pop("spice_min", None)
            current.pop("spice_max", None)
        updated = merge_rules(current, incoming)
        if override is not None:
            updated["budget_override"] = override
        if updated != rules:
            save_rules(u, db, updated)
            invalidate(u, db)
        return updated


def save_rules(u, db, rules):
    db.execute("INSERT INTO cart_rules VALUES(?,?) ON CONFLICT(user_id) DO UPDATE SET rules=excluded.rules",
               (u["id"], json.dumps(rules, sort_keys=True)))


def invalidate(u, db):
    db.execute("UPDATE previews SET used=1 WHERE user_id=? AND used=0", (u["id"],))


def total_limit(u, rules):
    default = rules.get("budget_override", u["budget"])
    return min(default, rules.get("max_total", default))


def matches(u, dish, rules):
    if rules.get("unsupported"):
        return False
    profile = dict(u)
    profile["diet"] = max((u["diet"], rules.get("diet", "nonveg")), key=DIET_ORDER.index)
    profile["allergens"] = [*u["allergens"], *rules.get("allergens", ())]
    return (allowed(profile, dish)
            and dish["spice_level"] >= rules.get("spice_min", 1)
            and dish["spice_level"] <= rules.get("spice_max", 5)
            and eta(u, dish) <= rules.get("max_eta", float("inf")))


def search(u, cuisine=None, max_price=None, min_rating=None, max_eta=None, spice_min=None,
           query=None, diet=None, allergens=None, spice_max=None):
    with connect() as db:
        rules = merge_rules(get_rules(u, db), dict(max_eta=max_eta, spice_min=spice_min,
                           spice_max=spice_max, diet=diet, allergens=allergens))
    candidates = {}
    for dish in DISHES.values():
        restaurant = RESTAURANTS[dish["restaurant_id"]]
        if restaurant["city"] != u["city"] or not restaurant["is_open"]:
            continue
        if cuisine and cuisine.casefold() not in restaurant["cuisine"].casefold():
            continue
        if min_rating is not None and restaurant["rating"] < min_rating:
            continue
        if dish["price"] > min(total_limit(u, rules), max_price if max_price is not None else float("inf")):
            continue
        if not matches(u, dish, rules):
            continue
        if query and not all(word.casefold() in f'{dish["id"]} {dish["name"]} {restaurant["id"]} {restaurant["name"]} {restaurant["cuisine"]}'.casefold()
                             for word in query.split()):
            continue
        candidates.setdefault(restaurant["id"], []).append(dish)
    rows = []
    for restaurant_id, dishes in candidates.items():
        restaurant = RESTAURANTS[restaurant_id]
        ranked = sorted(dishes, key=lambda dish: (-dish["rating"], eta(u, dish), dish["price"]))
        rows.append({key: restaurant[key] for key in ("id", "name", "cuisine", "rating")} |
                    {"min_eta": min(eta(u, d) for d in dishes), "matching_dishes": len(dishes),
                     "matches": [{**{k: d[k] for k in ("id", "name", "price", "spice_level", "allergens")},
                                  "eta": eta(u, d)} for d in ranked[:3]]})
    return sorted(rows, key=lambda r: (-r["rating"], r["min_eta"]))


def menu(u, restaurant_id, **filters):
    restaurant = RESTAURANTS.get(restaurant_id)
    if not restaurant or restaurant["city"] != u["city"]:
        raise ValueError("Restaurant not found in your city.")
    with connect() as db:
        rules = merge_rules(get_rules(u, db), filters)
    return [{**dish, "eta": eta(u, dish)} for dish in DISHES.values()
            if dish["restaurant_id"] == restaurant_id and matches(u, dish, rules)]


def validate_cart(u, result, rules):
    if not in_service_area(u["city"], (u["lat"], u["lng"])):
        raise ValueError("Update your delivery location in Profile before continuing. The saved point is outside the city service area.")
    if result["total"] > total_limit(u, rules):
        raise ValueError(f'This cart exceeds your Ã¢â€šÂ¹{total_limit(u, rules)} spending limit.')
    for dish in result["items"]:
        restaurant = RESTAURANTS[dish["restaurant_id"]]
        if not restaurant["is_open"] or restaurant["city"] != u["city"] or not matches(u, dish, rules):
            raise ValueError("A cart item is unavailable or conflicts with your restrictions.")


def edit(u, dish_id, quantity=1, action="add", max_total=None, replace_dish_id=None, restrictions=None):
    if dish_id not in DISHES or action not in {"add", "set", "remove", "replace"}:
        raise ValueError("Invalid cart edit.")
    if action != "remove" and not 1 <= quantity <= 20:
        raise ValueError("Quantity must be between 1 and 20.")
    if max_total is not None and max_total < 0:
        raise ValueError("Spending limits cannot be negative.")
    incoming = {**(restrictions or {}), "max_total": max_total}
    if any(value is not None for value in incoming.values()):
        set_rules(u, incoming)
    with connect() as db:
        begin_write(db, u["id"])
        rules = get_rules(u, db)
        old = db.execute("SELECT qty FROM cart WHERE user_id=? AND dish_id=?", (u["id"], dish_id)).fetchone()
        if action == "add" and old:
            quantity += old["qty"]
        if action == "replace":
            if not replace_dish_id or replace_dish_id == dish_id:
                raise ValueError("Choose an existing dish and a different replacement.")
            removed = db.execute("DELETE FROM cart WHERE user_id=? AND dish_id=?",
                                 (u["id"], replace_dish_id))
            if removed.rowcount != 1:
                raise ValueError("The dish to replace is not in your cart.")
            if old:
                quantity += old["qty"]
        if quantity > 20:
            raise ValueError("Maximum quantity is 20.")
        if action == "remove":
            db.execute("DELETE FROM cart WHERE user_id=? AND dish_id=?", (u["id"], dish_id))
        else:
            db.execute("""INSERT INTO cart VALUES(?,?,?)
                          ON CONFLICT(user_id,dish_id) DO UPDATE SET qty=excluded.qty""",
                       (u["id"], dish_id, quantity))
        save_rules(u, db, rules)
        result = cart(u, db)
        if action != "remove":
            validate_cart(stored_user(u, db), result, rules)
        invalidate(u, db)
        return result


def reset_cart(u):
    with connect() as db:
        begin_write(db, u["id"])
        db.execute("DELETE FROM cart WHERE user_id=?", (u["id"],))
        db.execute("DELETE FROM cart_rules WHERE user_id=?", (u["id"],))
        invalidate(u, db)
        return cart(u, db)


def cart(u, db=None):
    if db is None:
        with connect() as connection:
            return cart(u, connection)
    u = stored_user(u, db)
    rows = db.execute("SELECT * FROM cart WHERE user_id=? ORDER BY dish_id", (u["id"],)).fetchall()
    items = []
    for row in rows:
        dish = DISHES[row["dish_id"]]
        items.append({**dish, "quantity": row["qty"], "eta": eta(u, dish),
                      "restaurant": RESTAURANTS[dish["restaurant_id"]]["name"]})
    rules = get_rules(u, db)
    return {"items": items, "total": sum(d["price"] * d["quantity"] for d in items),
            "spending_limit": total_limit(u, rules), "restrictions": rules, "delivery": delivery_details(u)}


def snapshot(c):
    return json.dumps([(d["id"],d["quantity"],d["price"]) for d in c["items"]])

def preview(u):
    with connect() as db:
        begin_write(db, u["id"])
        result = cart(u, db)
        if not result["items"]:
            raise ValueError("Your cart is empty.")
        validate_cart(stored_user(u, db), result, get_rules(u, db))
        preview_id = secrets.token_urlsafe(24)
        db.execute("UPDATE previews SET used=1 WHERE user_id=? AND used=0", (u["id"],))
        db.execute("INSERT INTO previews(id,user_id,snapshot,expires) VALUES(?,?,?,?)",
                   (preview_id, u["id"], snapshot(result), time.time() + 300))
    return {**result, "confirmation_id": preview_id, "expires_in": 300,
            "requires_extra_confirmation": result["total"] > 2000}


def place(u, confirmation_id, confirm=False, confirm_high=False):
    if not confirm:
        raise ValueError("Explicit confirmation is required.")
    with connect() as db:
        begin_write(db, u["id"])
        approval = db.execute("SELECT * FROM previews WHERE id=? AND user_id=?",
                              (confirmation_id, u["id"])).fetchone()
        result = cart(u, db)
        if (not approval or approval["used"] or approval["expires"] <= time.time()
                or approval["snapshot"] != snapshot(result) or not result["items"]):
            raise ValueError("Preview expired or cart changed. Request a new preview.")
        validate_cart(stored_user(u, db), result, get_rules(u, db))
        needs_second_approval = False
        if result["total"] > 2000:
            prior = db.execute("SELECT 1 FROM high_approvals WHERE preview_id=?",
                               (confirmation_id,)).fetchone()
            needs_second_approval = not prior or not confirm_high
            if needs_second_approval:
                db.execute("INSERT INTO high_approvals VALUES(?) ON CONFLICT DO NOTHING", (confirmation_id,))
        if not needs_second_approval:
            order_id = "TW" + secrets.token_hex(6).upper()
            db.execute("INSERT INTO orders(id,user_id,items,total,created,delivery) VALUES(?,?,?,?,?,?)",
                       (order_id, u["id"], json.dumps(result["items"]), result["total"], time.time(),
                        json.dumps(result["delivery"])))
            db.execute("UPDATE previews SET used=1 WHERE user_id=? AND used=0", (u["id"],))
            db.execute("DELETE FROM cart WHERE user_id=?", (u["id"],))
            db.execute("DELETE FROM cart_rules WHERE user_id=?", (u["id"],))
    if needs_second_approval:
        raise ValueError("Confirm the amount above Ã¢â€šÂ¹2,000 again.")
    return track(u, order_id)


def track(u,order_id):
    with connect() as db: row=db.execute("SELECT * FROM orders WHERE id=? AND user_id=?",(order_id,u["id"])).fetchone()
    if not row: raise ValueError("Order not found.")
    stages=["PLACED","ACCEPTED","PREPARING","OUT_FOR_DELIVERY","DELIVERED"]
    status="CANCELLED" if row["cancelled"] else stages[min(4,int((time.time()-row["created"])//15))]
    return {"id":row["id"],"status":status,"total":row["total"],"items":json.loads(row["items"]),
            "delivery":json.loads(row["delivery"]) if row["delivery"] else None}

def cancel(u, order_id):
    with connect() as db:
        result = db.execute(
            "UPDATE orders SET cancelled=1 WHERE id=? AND user_id=? AND cancelled=0 AND created>?",
            (order_id, u["id"], time.time() - 30),
        )
        if result.rowcount != 1:
            existing = db.execute("SELECT 1 FROM orders WHERE id=? AND user_id=?",
                                  (order_id, u["id"])).fetchone()
            if not existing:
                raise ValueError("Order not found.")
            raise ValueError("This order can no longer be cancelled.")
    return track(u, order_id)


def recent_items(u):
    with connect() as db:
        rows = db.execute(
            "SELECT items FROM orders WHERE user_id=? AND cancelled=0 ORDER BY created DESC LIMIT 5",
            (u["id"],),
        ).fetchall()
    return list(dict.fromkeys(dish["name"] for row in rows for dish in json.loads(row["items"])))[:8]
