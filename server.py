import asyncio
import json
import os
from contextlib import asynccontextmanager
from contextvars import ContextVar
from pathlib import Path
from typing import Annotated, Literal

from dotenv import load_dotenv
from fastapi import Depends, FastAPI, Header, HTTPException, Query
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from mcp.server.fastmcp import FastMCP
from mcp.server.transport_security import TransportSecuritySettings
from pydantic import BaseModel, Field, StrictBool, model_validator

load_dotenv(Path(__file__).with_name(".env"))

import commerce as c
from delivery import parse_pin
from postgres_store import UniqueViolation
from sqlite3 import IntegrityError
identity = ContextVar("identity")
genie_turn = ContextVar("genie_turn", default=False)
mcp = FastMCP(
    "Twiggy Genie",
    stateless_http=True,
    json_response=True,
    transport_security=TransportSecuritySettings(
        enable_dns_rebinding_protection=True,
        allowed_hosts=["localhost:*", "127.0.0.1:*", *os.getenv("MCP_HOSTS", "").split(",")],
        allowed_origins=["http://localhost:*", "http://127.0.0.1:*", *os.getenv("MCP_ORIGINS", "").split(",")],
    ),
)


Diet = Literal["veg", "jain", "eggetarian", "nonveg"]


class Restrictions(BaseModel):
    diet: Diet | None = None
    allergens: list[str] | None = Field(None, max_length=30)
    spice_min: int | None = Field(None, ge=1, le=5)
    spice_max: int | None = Field(None, ge=1, le=5)
    max_eta: int | None = Field(None, ge=1, le=1440)


class DishMatch(BaseModel):
    id: str
    name: str
    price: int
    spice_level: int
    allergens: list[str]
    eta: int


class Restaurant(BaseModel):
    id: str
    name: str
    cuisine: str
    rating: float
    min_eta: int
    matching_dishes: int
    matches: list[DishMatch]


class Dish(BaseModel):
    id: str
    restaurant_id: str
    name: str
    veg_type: str
    jain_friendly: bool
    spice_level: int
    allergens: list[str]
    price: int
    prep_minutes: int
    rating: float
    eta: int | None = None


class CartItem(Dish):
    quantity: int
    restaurant: str


class Cart(BaseModel):
    items: list[CartItem]
    total: int
    spending_limit: int | None = None
    restrictions: dict | None = None
    delivery: dict | None = None


class Preview(Cart):
    confirmation_id: str
    expires_in: int
    requires_extra_confirmation: bool


class Order(Cart):
    id: str
    status: str


@mcp.tool()
def search_restaurants(cuisine: str | None = None,
                       max_price: Annotated[int | None, Field(ge=0)] = None,
                       min_rating: Annotated[float | None, Field(ge=0, le=5)] = None,
                       max_eta: Annotated[int | None, Field(ge=1, le=1440)] = None,
                       spice_min: Annotated[int | None, Field(ge=1, le=5)] = None,
                       query: str | None = None, diet: Diet | None = None, veg: bool = False,
                       allergens: list[str] | None = None,
                       spice_max: Annotated[int | None, Field(ge=1, le=5)] = None,
                       max_total: Annotated[int | None, Field(ge=0)] = None) -> list[Restaurant]:
    """Find open restaurants and exact matches. Explicit restrictions on MCP searches stay with the cart.
    max_price filters individual dishes; max_total sets a durable spending cap."""
    if veg and diet in (None, "eggetarian", "nonveg"):
        diet = "veg"
    user = identity.get()
    if not genie_turn.get():
        c.set_rules(user, dict(max_total=max_total, max_eta=max_eta, spice_min=spice_min,
                              spice_max=spice_max, diet=diet, allergens=allergens))
    return c.search(user, cuisine, max_price, min_rating, max_eta, spice_min, query,
                    diet, allergens, spice_max)


@mcp.tool()
def get_menu(restaurant_id: str, restrictions: Restrictions | None = None) -> list[Dish]:
    """List compatible dishes with price, allergens, spice level and delivery time."""
    user = identity.get()
    filters = restrictions.model_dump(exclude_none=True) if restrictions else {}
    if filters and not genie_turn.get():
        c.set_rules(user, filters)
    return c.menu(user, restaurant_id, **filters)


@mcp.tool()
def add_to_cart(dish_id: str, quantity: int = 1,
                action: Literal["add", "set", "remove", "replace"] = "add",
                max_total: int | None = None, replace_dish_id: str | None = None,
                restrictions: Restrictions | None = None) -> Cart:
    """Edit the cart. Pass explicit spending and dish restrictions so they persist through checkout.
    For an atomic swap use action=replace, with the old dish in replace_dish_id."""
    return c.edit(identity.get(), dish_id, quantity, action, max_total, replace_dish_id,
                  restrictions.model_dump(exclude_none=True) if restrictions else None)


@mcp.tool()
def view_cart() -> Cart:
    """Show the current cart and total in rupees."""
    return c.cart(identity.get())


@mcp.tool()
def preview_order() -> Preview:
    """Show the exact cart and issue a five-minute confirmation ID. Ask the customer to approve."""
    return c.preview(identity.get())


@mcp.tool()
def place_order(confirmation_id: str, confirm: StrictBool = False, confirm_high: StrictBool = False) -> Order:
    """Place after explicit approval. Above â‚¹2,000 submit confirm first, then confirm_high after a second approval."""
    return c.place(identity.get(), confirmation_id, confirm, confirm_high)


@mcp.tool()
def track_order(order_id: str) -> Order:
    """Show the current status of an order belonging to this user."""
    return c.track(identity.get(), order_id)


@mcp.tool()
def cancel_order(order_id: str) -> Order:
    """Cancel the user's order before the restaurant starts preparing it."""
    return c.cancel(identity.get(), order_id)


def authenticate(authorization: str | None):
    if authorization and authorization.startswith("Bearer "):
        try:
            return c.user_for(authorization[7:])
        except ValueError:
            pass
    raise HTTPException(401, "Sign in to continue.", headers={"WWW-Authenticate": "Bearer"})


def current_user(authorization: str | None = Header(default=None)):
    return authenticate(authorization)


@asynccontextmanager
async def lifespan(app):
    c.init()
    async with mcp.session_manager.run():
        yield


mcp_app = mcp.streamable_http_app()
app = FastAPI(lifespan=lifespan)


@app.middleware("http")
async def authenticate_mcp(request, call_next):
    if request.url.path.rstrip("/") != "/mcp":
        return await call_next(request)
    try:
        user = authenticate(request.headers.get("authorization"))
    except HTTPException as error:
        return JSONResponse({"detail": error.detail}, error.status_code, headers=error.headers)
    marker = identity.set(user)
    try:
        return await call_next(request)
    finally:
        identity.reset(marker)


@app.exception_handler(ValueError)
async def invalid_request(request, error):
    return JSONResponse({"detail": str(error)}, status_code=400)


class DeliveryInput(BaseModel):
    address: str = Field("City centre", min_length=1, max_length=300)
    lat: float | None = Field(None, ge=-90, le=90)
    lng: float | None = Field(None, ge=-180, le=180)
    map_pin: str | None = Field(None, max_length=2000)

    @model_validator(mode="after")
    def check_coordinate_pair(self):
        if self.map_pin and self.map_pin.strip():
            if self.lat is not None or self.lng is not None:
                raise ValueError("Use either a map pin or coordinates.")
            self.lat, self.lng = parse_pin(self.map_pin)
        if (self.lat is None) != (self.lng is None):
            raise ValueError("Supply both delivery coordinates or neither.")
        return self


class Profile(DeliveryInput):
    diet: Diet = "veg"
    allergens: list[str] = Field(default_factory=list, max_length=30)
    city: str = "Bengaluru"
    budget: int = Field(500, gt=0, le=100000)


class Credentials(BaseModel):
    email: str = Field(min_length=3, max_length=254)
    password: str = Field(min_length=8, max_length=128)


class EditableProfile(Profile):
    display_name: str | None = Field(None, max_length=60)

    @model_validator(mode="after")
    def clean_display_name(self):
        if self.display_name is not None:
            self.display_name = " ".join(self.display_name.split())
        return self


class Signup(EditableProfile, Credentials):
    pass


@app.post("/api/eval/token")
def eval_token(profile: Profile):
    if os.getenv("ENABLE_EVAL_TOKENS", "1") != "1":
        raise HTTPException(404)
    token, _ = c.create_user(**profile.model_dump(exclude={"map_pin"}))
    return {"token": token}


@app.post("/api/signup")
def signup(profile: Signup):
    details = profile.model_dump(exclude={"map_pin"})
    details["email"] = details["email"].strip().lower()
    if "@" not in details["email"]:
        raise ValueError("Enter a valid email.")
    try:
        token, _ = c.create_user(**details)
    except (IntegrityError, UniqueViolation):
        raise HTTPException(409, "Email already registered.")
    return {"token": token}


@app.post("/api/login")
def login(credentials: Credentials):
    return {"token": c.login(credentials.email.strip().lower(), credentials.password)}


@app.post("/api/logout", status_code=204)
def logout(authorization: str = Header()):
    authenticate(authorization)
    c.revoke(authorization[7:])


@app.get("/api/me")
def me(user=Depends(current_user)):
    return {**user, "delivery": c.delivery_details(user)}


@app.post("/api/me/profile")
def update_profile(profile: EditableProfile, user=Depends(current_user)):
    updated = c.save_profile(user, **profile.model_dump(exclude={"map_pin"}))
    return {**updated, "delivery": c.delivery_details(updated)}


@app.post("/api/me/delivery")
def update_delivery(delivery: DeliveryInput, user=Depends(current_user)):
    updated = c.save_delivery(user, delivery.address, delivery.lat, delivery.lng)
    return {**updated, "delivery": c.delivery_details(updated)}


@app.get("/api/cart")
def api_cart(user=Depends(current_user)):
    return c.cart(user)


@app.get("/api/orders/{order_id}/events")
async def order_events(order_id: str, user=Depends(current_user)):
    c.track(user, order_id)

    async def events():
        last = None
        while True:
            order = c.track(user, order_id)
            if last != order["status"]:
                yield "data: " + json.dumps(order) + "\n\n"
                last = order["status"]
            if last in {"DELIVERED", "CANCELLED"}:
                break
            await asyncio.sleep(2)

    return StreamingResponse(events(), media_type="text/event-stream")


static = Path(__file__).with_name("static")
app.mount("/static", StaticFiles(directory=static), name="static")


@app.get("/")
def home():
    return FileResponse(static / "index.html")


# These routes share the commerce checks used by MCP.
import agent
from intent import parse_request


class ChatMessage(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(min_length=1, max_length=3000)


class ChatRequest(BaseModel):
    prefer_live_model: bool = False
    messages: list[ChatMessage] = Field(min_length=1, max_length=20)


@app.post("/api/chat")
async def chat(request: ChatRequest, user=Depends(current_user)):
    if request.messages[-1].role != "user":
        raise ValueError("Send a user message to continue.")
    messages = [message.model_dump() for message in request.messages]
    # Only the current message can add server rules. They persist across follow-ups.
    request_text = messages[-1]["content"]
    incoming = parse_request(request_text)
    if "less spicy" in request_text.casefold():
        items = c.cart(user)["items"]
        if len(items) == 1:
            incoming["spice_max"] = max(1, items[0]["spice_level"] - 1)
    rules = c.set_rules(user, incoming, revise_spice="spice_max" in incoming or "spice_min" in incoming)

    async def stream():
        marker = identity.set(user)
        turn = genie_turn.set(True)
        try:
            async for event in agent.reply(user, messages, mcp, rules, prefer_live_model=request.prefer_live_model):
                yield json.dumps(event, ensure_ascii=False) + "\n"
        finally:
            genie_turn.reset(turn)
            identity.reset(marker)

    return StreamingResponse(stream(), media_type="application/x-ndjson")


@app.get("/api/restaurants")
def restaurants(query: str | None = None, cuisine: str | None = None,
                max_price: int | None = None, min_rating: float | None = None,
                max_eta: int | None = None, spice_min: int | None = None,
                spice_max: int | None = None, veg: bool = False, diet: Diet | None = None,
                allergens: list[str] | None = Query(None),
                user=Depends(current_user)):
    if veg and diet in (None, "eggetarian", "nonveg"):
        diet = "veg"
    return c.search(user, cuisine, max_price, min_rating, max_eta, spice_min, query,
                    diet, allergens, spice_max)


@app.get("/api/restaurants/{restaurant_id}/menu")
def restaurant_menu(restaurant_id: str, user=Depends(current_user)):
    return c.menu(user, restaurant_id)


class EditRequest(BaseModel):
    dish_id: str
    quantity: int = 1
    action: Literal["add", "set", "remove", "replace"] = "add"
    max_total: int | None = Field(None, ge=0)
    replace_dish_id: str | None = None
    restrictions: Restrictions | None = None


class BudgetOverride(BaseModel):
    amount: int = Field(gt=0, le=100000)
    confirm: Literal[True]


@app.post("/api/cart/budget")
def approve_budget(request: BudgetOverride, user=Depends(current_user)):
    c.set_rules(user, {}, override=request.amount)
    return c.cart(user)


@app.post("/api/cart/reset")
def reset_cart(user=Depends(current_user)):
    return c.reset_cart(user)


@app.post("/api/cart")
def edit_cart(request: EditRequest, user=Depends(current_user)):
    return c.edit(user, **request.model_dump())


@app.post("/api/checkout/preview")
def checkout_preview(user=Depends(current_user)):
    return c.preview(user)


@app.post("/api/checkout/decline", status_code=204)
def decline(user=Depends(current_user)):
    with c.connect() as db:
        c.begin_write(db, user['id'])
        c.invalidate(user, db)


class Approval(BaseModel):
    confirmation_id: str
    confirm_high: bool = False


@app.post("/api/checkout/approve")
def approve(request: Approval, user=Depends(current_user)):
    try:
        return c.place(user, request.confirmation_id, True, request.confirm_high)
    except ValueError as error:
        if str(error).startswith("Confirm the amount"):
            return {"requires_extra_confirmation": True}
        raise


@app.get("/api/orders")
def api_orders(user=Depends(current_user)):
    with c.connect() as db:
        ids = db.execute("SELECT id FROM orders WHERE user_id=? ORDER BY created DESC", (user["id"],)).fetchall()
    return [c.track(user, row["id"]) for row in ids]


@app.get("/api/orders/{order_id}")
def api_order(order_id: str, user=Depends(current_user)):
    return c.track(user, order_id)


@app.post("/api/orders/{order_id}/cancel")
def cancel(order_id: str, user=Depends(current_user)):
    return c.cancel(user, order_id)


app.mount("/", mcp_app)
