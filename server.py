import asyncio
import json
import os
import sqlite3
from contextlib import asynccontextmanager
from contextvars import ContextVar
from pathlib import Path
from typing import Literal

from dotenv import load_dotenv
from fastapi import Depends, FastAPI, Header, HTTPException
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from mcp.server.fastmcp import FastMCP
from mcp.server.transport_security import TransportSecuritySettings
from pydantic import BaseModel, Field

import commerce as c

load_dotenv(Path(__file__).with_name(".env"))
identity = ContextVar("identity")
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


class Restaurant(BaseModel):
    id: str
    name: str
    cuisine: str
    rating: float
    min_eta: int
    matching_dishes: int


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


class Preview(Cart):
    confirmation_id: str
    expires_in: int
    requires_extra_confirmation: bool


class Order(Cart):
    id: str
    status: str


@mcp.tool()
def search_restaurants(cuisine: str | None = None, max_price: int | None = None,
                       min_rating: float | None = None, max_eta: int | None = None,
                       spice_min: int | None = None, query: str | None = None) -> list[Restaurant]:
    """Find open restaurants with dishes compatible with the signed-in profile."""
    return c.search(identity.get(), cuisine, max_price, min_rating, max_eta, spice_min, query)


@mcp.tool()
def get_menu(restaurant_id: str) -> list[Dish]:
    """List compatible dishes with price, allergens, spice level and estimated delivery time."""
    return c.menu(identity.get(), restaurant_id)


@mcp.tool()
def add_to_cart(dish_id: str, quantity: int = 1,
                action: Literal["add", "set", "remove"] = "add",
                max_total: int | None = None) -> Cart:
    """Edit the cart. Use max_total when the customer states a hard spending limit."""
    return c.edit(identity.get(), dish_id, quantity, action, max_total)


@mcp.tool()
def view_cart() -> Cart:
    """Show the current cart and total in rupees."""
    return c.cart(identity.get())


@mcp.tool()
def preview_order() -> Preview:
    """Show the exact cart and issue a five-minute confirmation ID. Ask the customer to approve."""
    return c.preview(identity.get())


@mcp.tool()
def place_order(confirmation_id: str, confirm: bool = False, confirm_high: bool = False) -> Order:
    """Place after explicit approval. Above ₹2,000 submit confirm first, then confirm_high after a second approval."""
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


class Profile(BaseModel):
    diet: Literal["veg", "jain", "eggetarian", "nonveg"] = "veg"
    allergens: list[str] = Field(default_factory=list, max_length=30)
    city: str = "Bengaluru"
    budget: int = Field(500, gt=0, le=100000)
    address: str = Field("City centre", min_length=1, max_length=300)
    lat: float | None = Field(None, ge=-90, le=90)
    lng: float | None = Field(None, ge=-180, le=180)


class Credentials(BaseModel):
    email: str = Field(min_length=3, max_length=254)
    password: str = Field(min_length=8, max_length=128)


class Signup(Profile, Credentials):
    pass


@app.post("/api/eval/token")
def eval_token(profile: Profile):
    if os.getenv("ENABLE_EVAL_TOKENS", "1") != "1":
        raise HTTPException(404)
    token, _ = c.create_user(**profile.model_dump())
    return {"token": token}


@app.post("/api/signup")
def signup(profile: Signup):
    details = profile.model_dump()
    details["email"] = details["email"].strip().lower()
    if "@" not in details["email"]:
        raise ValueError("Enter a valid email.")
    try:
        token, _ = c.create_user(**details)
    except sqlite3.IntegrityError:
        raise HTTPException(409, "Email already registered.")
    return {"token": token}


@app.post("/api/login")
def login(credentials: Credentials):
    return {"token": c.login(credentials.email.strip().lower(), credentials.password)}


@app.get("/api/me")
def me(user=Depends(current_user)):
    return user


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
import re
import agent


class ChatMessage(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(min_length=1, max_length=3000)


class ChatRequest(BaseModel):
    messages: list[ChatMessage] = Field(min_length=1, max_length=20)


@app.post("/api/chat")
async def chat(request: ChatRequest, user=Depends(current_user)):
    if request.messages[-1].role != "user":
        raise ValueError("Send a user message to continue.")
    messages = [message.model_dump() for message in request.messages]
    max_total = None
    for message in messages:
        if message["role"] == "user":
            match = re.search(r"(?:under|within|up to|at most|max(?:imum)?|budget(?: of| is)?)\s*(?:₹|rs\.?\s*)?\s*([\d,]+)", message["content"], re.I)
            if match:
                max_total = int(match[1].replace(",", ""))
                if "under" in match[0].lower():
                    max_total -= 1

    async def stream():
        marker = identity.set(user)
        try:
            async for event in agent.reply(user, messages, mcp, max_total):
                yield json.dumps(event, ensure_ascii=False) + "\n"
        finally:
            identity.reset(marker)

    return StreamingResponse(stream(), media_type="application/x-ndjson")


@app.get("/api/restaurants")
def restaurants(query: str | None = None, user=Depends(current_user)):
    return c.search(user, query=query)


@app.get("/api/restaurants/{restaurant_id}/menu")
def restaurant_menu(restaurant_id: str, user=Depends(current_user)):
    return c.menu(user, restaurant_id)


class EditRequest(BaseModel):
    dish_id: str
    quantity: int = 1
    action: Literal["add", "set", "remove"] = "add"


@app.post("/api/cart")
def edit_cart(request: EditRequest, user=Depends(current_user)):
    return c.edit(user, **request.model_dump())


@app.post("/api/checkout/preview")
def checkout_preview(user=Depends(current_user)):
    return c.preview(user)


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


@app.post("/api/orders/{order_id}/cancel")
def cancel(order_id: str, user=Depends(current_user)):
    return c.cancel(user, order_id)


app.mount("/", mcp_app)
