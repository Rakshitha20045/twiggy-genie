import json, sqlite3, math, time, secrets, hashlib, hmac, os
from pathlib import Path

ROOT = Path(__file__).parent
DB = Path(os.getenv("TWIGGY_DB", ROOT / "twiggy.db"))
RESTAURANTS = {x["id"]: x for x in json.loads((ROOT / "data/restaurants.json").read_text(encoding="utf-8-sig"))}
DISHES = {x["id"]: x for x in json.loads((ROOT / "data/dishes.json").read_text(encoding="utf-8-sig"))}
CENTERS = {"Bengaluru": (12.9716,77.5946), "Mumbai": (19.076,72.8777), "Delhi": (28.6139,77.209), "Hyderabad": (17.385,78.4867), "Chennai": (13.0827,80.2707), "Pune": (18.5204,73.8567)}

def connect():
    db = sqlite3.connect(DB, timeout=15)
    db.row_factory = sqlite3.Row
    return db

def init():
    with connect() as db:
        db.executescript("""
        CREATE TABLE IF NOT EXISTS users(id INTEGER PRIMARY KEY, email TEXT UNIQUE, password TEXT, token TEXT UNIQUE, diet TEXT, allergens TEXT, city TEXT, budget INTEGER, address TEXT, lat REAL, lng REAL);
        CREATE TABLE IF NOT EXISTS cart(user_id INTEGER, dish_id TEXT, qty INTEGER, PRIMARY KEY(user_id,dish_id));
        CREATE TABLE IF NOT EXISTS previews(id TEXT PRIMARY KEY, user_id INTEGER, snapshot TEXT, expires REAL, used INTEGER DEFAULT 0);
        CREATE TABLE IF NOT EXISTS orders(id TEXT PRIMARY KEY, user_id INTEGER, items TEXT, total INTEGER, created REAL, cancelled INTEGER DEFAULT 0);
        CREATE TABLE IF NOT EXISTS high_approvals(preview_id TEXT PRIMARY KEY);
        CREATE TABLE IF NOT EXISTS chats(id INTEGER PRIMARY KEY, user_id INTEGER, role TEXT, content TEXT);
        """)

def profile(row):
    d = dict(row)
    d.pop("password", None)
    d.pop("token", None)
    d["allergens"] = json.loads(d["allergens"])
    return d

def create_user(diet="veg", allergens=None, city="Bengaluru", budget=500, email=None, password=None, address="City centre", lat=None, lng=None):
    if diet not in ("veg","jain","eggetarian","nonveg") or city not in CENTERS or budget <= 0:
        raise ValueError("Choose a valid diet, city and budget.")
    if email and (not password or len(password)<8):
        raise ValueError("Use a password of at least 8 characters.")
    encoded = None
    if password:
        salt = secrets.token_hex(16)
        encoded = salt + ":" + hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), 210000).hex()
    token = secrets.token_urlsafe(32)
    center = CENTERS[city]
    with connect() as db:
        cur = db.execute("INSERT INTO users(email,password,token,diet,allergens,city,budget,address,lat,lng) VALUES(?,?,?,?,?,?,?,?,?,?)", (email,encoded,token,diet,json.dumps(allergens or []),city,budget,address,lat if lat is not None else center[0],lng if lng is not None else center[1]))
        return token, cur.lastrowid

def user_for(token):
    with connect() as db:
        row = db.execute("SELECT * FROM users WHERE token=?", (token,)).fetchone()
    if not row: raise ValueError("Sign in to continue.")
    return profile(row)

def login(email, password):
    with connect() as db:
        row = db.execute("SELECT * FROM users WHERE email=?", (email,)).fetchone()
    if not row or not row["password"]: raise ValueError("Email or password is incorrect.")
    salt, digest = row["password"].split(":")
    actual = hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), 210000).hex()
    if not hmac.compare_digest(actual,digest): raise ValueError("Email or password is incorrect.")
    return row["token"]

def norm(value):
    value = str(value).strip().lower().replace("_", " ").replace("-", " ")
    aliases = {
        "peanuts": "peanut", "groundnut": "peanut", "groundnuts": "peanut",
        "eggs": "egg", "tree nuts": "tree nut", "milk": "dairy",
        "soya": "soy", "soybeans": "soy", "prawns": "shellfish",
        "shrimp": "shellfish", "crab": "shellfish",
    }
    return aliases.get(value, value)


def allowed(u,d):
    if u["diet"] == "veg" and d["veg_type"] != "veg": return False
    if u["diet"] == "jain" and (d["veg_type"] != "veg" or not d["jain_friendly"]): return False
    if u["diet"] == "eggetarian" and d["veg_type"] not in ("veg","egg"): return False
    return not ({norm(x) for x in u["allergens"]} & {norm(x) for x in d["allergens"]})

def eta(u,d):
    r = RESTAURANTS[d["restaurant_id"]]
    a,b,c,e = map(math.radians,(u["lat"],u["lng"],r["lat"],r["lng"]))
    h = math.sin((c-a)/2)**2 + math.cos(a)*math.cos(c)*math.sin((e-b)/2)**2
    km = 6371*2*math.asin(min(1,math.sqrt(h)))
    return d["prep_minutes"] + math.ceil(km/18*60) + 5

def search(u,cuisine=None,max_price=None,min_rating=None,max_eta=None,spice_min=None,query=None):
    result=[]
    for r in RESTAURANTS.values():
        if r["city"] != u["city"] or not r["is_open"]: continue
        if cuisine and cuisine.lower() not in r["cuisine"].lower(): continue
        if min_rating is not None and r["rating"] < min_rating: continue
        ds=[d for d in DISHES.values() if d["restaurant_id"]==r["id"] and allowed(u,d)
            and (max_price is None or d["price"]<=max_price)
            and (max_eta is None or eta(u,d)<=max_eta)
            and (spice_min is None or d["spice_level"]>=spice_min)
            and (not query or query.lower() in (d["name"]+" "+r["name"]+" "+r["cuisine"]).lower())]
        if ds: result.append({"id":r["id"],"name":r["name"],"cuisine":r["cuisine"],"rating":r["rating"],"min_eta":min(eta(u,d) for d in ds),"matching_dishes":len(ds)})
    return sorted(result,key=lambda r:(-r["rating"],r["min_eta"]))

def menu(u,restaurant_id):
    r=RESTAURANTS.get(restaurant_id)
    if not r or r["city"]!=u["city"]: raise ValueError("Restaurant not found in your city.")
    return [{**d,"eta":eta(u,d)} for d in DISHES.values() if d["restaurant_id"]==restaurant_id and allowed(u,d)]

def edit(u, dish_id, quantity=1, action="add", max_total=None):
    dish = DISHES.get(dish_id)
    if not dish or action not in {"add", "set", "remove"}:
        raise ValueError("Invalid cart edit.")
    if action != "remove":
        restaurant = RESTAURANTS[dish["restaurant_id"]]
        if not 1 <= quantity <= 20:
            raise ValueError("Quantity must be between 1 and 20.")
        if not restaurant["is_open"] or restaurant["city"] != u["city"] or not allowed(u, dish):
            raise ValueError("This dish does not meet your profile or availability.")
    with connect() as db:
        db.execute("BEGIN IMMEDIATE")
        old = db.execute("SELECT qty FROM cart WHERE user_id=? AND dish_id=?",
                         (u["id"], dish_id)).fetchone()
        if action == "add" and old:
            quantity += old["qty"]
        if quantity > 20:
            raise ValueError("Maximum quantity is 20.")
        if action == "remove":
            db.execute("DELETE FROM cart WHERE user_id=? AND dish_id=?", (u["id"], dish_id))
        else:
            db.execute("""INSERT INTO cart VALUES(?,?,?)
                          ON CONFLICT(user_id,dish_id) DO UPDATE SET qty=excluded.qty""",
                       (u["id"], dish_id, quantity))
        result = cart(u, db)
        if action != "remove" and max_total is not None and result["total"] > max_total:
            raise ValueError("This edit exceeds your spending limit.")
        # Returning to the same items later still requires a fresh approval.
        db.execute("UPDATE previews SET used=1 WHERE user_id=? AND used=0", (u["id"],))
        return result


def cart(u, db=None):
    if db is None:
        with connect() as connection:
            return cart(u, connection)
    rows = db.execute("SELECT * FROM cart WHERE user_id=? ORDER BY dish_id", (u["id"],)).fetchall()
    items = []
    for row in rows:
        dish = DISHES[row["dish_id"]]
        items.append({**dish, "quantity": row["qty"], "eta": eta(u, dish),
                      "restaurant": RESTAURANTS[dish["restaurant_id"]]["name"]})
    return {"items": items, "total": sum(d["price"] * d["quantity"] for d in items)}


def snapshot(c):
    return json.dumps([(d["id"],d["quantity"],d["price"]) for d in c["items"]])

def preview(u):
    with connect() as db:
        db.execute("BEGIN IMMEDIATE")
        result = cart(u, db)
        if not result["items"]:
            raise ValueError("Your cart is empty.")
        for dish in result["items"]:
            if not allowed(u, dish) or not RESTAURANTS[dish["restaurant_id"]]["is_open"]:
                raise ValueError("A cart item is unavailable for your profile.")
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
        db.execute("BEGIN IMMEDIATE")
        approval = db.execute("SELECT * FROM previews WHERE id=? AND user_id=?",
                              (confirmation_id, u["id"])).fetchone()
        result = cart(u, db)
        if (not approval or approval["used"] or approval["expires"] <= time.time()
                or approval["snapshot"] != snapshot(result) or not result["items"]):
            raise ValueError("Preview expired or cart changed. Request a new preview.")
        if any(not allowed(u, d) or not RESTAURANTS[d["restaurant_id"]]["is_open"]
               for d in result["items"]):
            raise ValueError("A dish is no longer available.")
        needs_second_approval = False
        if result["total"] > 2000:
            prior = db.execute("SELECT 1 FROM high_approvals WHERE preview_id=?",
                               (confirmation_id,)).fetchone()
            needs_second_approval = not prior or not confirm_high
            if needs_second_approval:
                db.execute("INSERT OR IGNORE INTO high_approvals VALUES(?)", (confirmation_id,))
        if not needs_second_approval:
            order_id = "TW" + secrets.token_hex(6).upper()
            db.execute("INSERT INTO orders(id,user_id,items,total,created) VALUES(?,?,?,?,?)",
                       (order_id, u["id"], json.dumps(result["items"]), result["total"], time.time()))
            db.execute("UPDATE previews SET used=1 WHERE user_id=? AND used=0", (u["id"],))
            db.execute("DELETE FROM cart WHERE user_id=?", (u["id"],))
    if needs_second_approval:
        raise ValueError("Confirm the amount above ₹2,000 again.")
    return track(u, order_id)


def track(u,order_id):
    with connect() as db: row=db.execute("SELECT * FROM orders WHERE id=? AND user_id=?",(order_id,u["id"])).fetchone()
    if not row: raise ValueError("Order not found.")
    stages=["PLACED","ACCEPTED","PREPARING","OUT_FOR_DELIVERY","DELIVERED"]
    status="CANCELLED" if row["cancelled"] else stages[min(4,int((time.time()-row["created"])//15))]
    return {"id":row["id"],"status":status,"total":row["total"],"items":json.loads(row["items"])}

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
