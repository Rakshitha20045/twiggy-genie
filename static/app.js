import {allergenLabels, diets, foodImage, icon, representativeDish, spokenReply} from "./ui.js?v=dish-art-3";

const find = (id) => document.getElementById(id);
let token = sessionStorage.getItem("twiggyToken");
let signup = false, busy = false, pending = null, history = [], voiceTranscript = false;
function speak(text) {
  if (!voiceTranscript || !window.speechSynthesis || !window.SpeechSynthesisUtterance) return;
  try {
    speechSynthesis.cancel();
    const utterance = new SpeechSynthesisUtterance(spokenReply(text));
    utterance.lang = "en-IN";
    speechSynthesis.speak(utterance);
  } catch {
    voiceStatus("Spoken output is unavailable. The reply is shown in chat.");
  }
}
const currency = new Intl.NumberFormat("en-IN", {style:"currency", currency:"INR", maximumFractionDigits:0});
const validAmount = (value) => Number.isFinite(value) && value >= 0;
const money = (amount) => validAmount(amount) ? currency.format(amount) : "Amount unavailable";
let lastVerifiedLimit = null;
let failedCartRequest = null;
let cartSnapshot = null;
const make = (tag, text, parent, className) => {
  const node = document.createElement(tag);
  node.textContent = text;
  if (className) node.className = className;
  parent.append(node);
  return node;
};

let profile;
let page = "genie";
const orderCards = new Map();

const button = (parent, text, action, primary = false) => {
  const node = make("button", text, parent, primary ? "primary" : "");
  node.type = "button";
  node.onclick = async () => {
    if (node.disabled) return;
    node.disabled = true;
    try { await action(); }
    catch (error) {
      say(error.message, "error");
      const scope = parent.closest("#catalog, #orders, #cart-panel");
      if (scope?.id === "cart-panel") cartNotice(error.message, true);
      else if (scope) notice(scope, error.message, true);
    }
    finally { node.disabled = false; }
  };
  return node;
};
async function api(path, body) {
  const headers = token ? {Authorization: "Bearer " + token} : {};
  if (body !== undefined) headers["Content-Type"] = "application/json";
  const response = await fetch(path, {headers, cache:path === "/api/cart" && body === undefined ? "no-store" : "default", method:body === undefined ? "GET" : "POST", body:JSON.stringify(body)});
  const contentType = response.headers.get("content-type") || "";
  if (!response.ok) {
    const data = contentType.includes("json") ? await response.json().catch(() => null) : null;
    if (typeof data?.detail === "string") throw new Error(data.detail);
    if (response.status === 404) throw new Error("This server could not find the requested operation. Refresh the app and check that you are using the current Twiggy Genie server.");
    throw new Error(response.status === 422 ? "Check the form and try again." : "Twiggy Genie could not complete this request (" + response.status + ").");
  }
  if (response.status !== 204 && !contentType.includes("json") && !contentType.includes("text/event-stream")) {
    throw new Error("The server returned an unexpected response. Refresh the app and try again.");
  }
  return response;
}

function notice(parent, text, error = false) {
  const existing = parent.querySelector(":scope > .notice");
  existing?.remove();
  const node = make("p", text, parent, "notice " + (error ? "error" : "success"));
  node.setAttribute("role", error ? "alert" : "status");
  parent.prepend(node);
}

function cartNotice(text, error = false) {
  const node = find("cart-feedback");
  node.hidden = !text;
  node.className = "notice " + (error ? "error" : "success");
  node.textContent = text;
}

function revealMessages() {
  find("welcome").hidden = true;
  find("messages").hidden = false;
  const log = find("messages");
  return {log, follow: log.scrollHeight - log.scrollTop - log.clientHeight < 80};
}

function say(text, role = "") {
  const {log, follow} = revealMessages();
  const safety = /catalog cannot verify|cannot verify (?:that|your)/i.test(text);
  const category = role === "trace" ? "trace" : "bubble " + role + (safety ? " safety" : "");
  const message = make("p", text, log, category);
  if (safety) {
    const title = document.createElement("strong");
    icon("warning", title);
    title.append("Dietary restriction could not be verified");
    message.prepend(title);
  }
  if (follow || role === "user") log.scrollTop = log.scrollHeight;
}

const views = {
  genie: ["Genie AI", "Find your next meal with a conversation."],
  explore: ["Explore", "Browse restaurants and dishes that fit your preferences."],
  orders: ["My orders", "Follow active deliveries and revisit past orders."],
  profile: ["Profile & preferences", "Review the details Genie uses to find your food."]
};

function showPage(next) {
  const previous = page;
  page = next;
  find("workspace").dataset.page = next;
  find("page-title").textContent = views[next][0];
  find("page-description").textContent = views[next][1];
  find("profile-page").hidden = next !== "profile";
  (next === "profile" ? find("profile-page").querySelector(".profile-account") : find("header-actions")).append(find("logout"));
  find("orders-page").hidden = next !== "orders";
  find("catalog").hidden = next !== "explore";
  find("browse").hidden = next !== "genie";
  document.querySelectorAll("[data-view]").forEach(node => {
    if (node.dataset.view === next) node.setAttribute("aria-current", "page");
    else node.removeAttribute("aria-current");
  });
  (next === "profile" ? find("profile-delivery") : find("cart-delivery")).append(find("delivery-settings"));
  const editing = next === "profile";
  find("edit-preferences").hidden = !editing;
  find("save-profile").textContent = editing ? "Save profile" : "Save delivery location";
  if (previous !== next && profile) showDelivery(profile.delivery);
  (next === "orders" ? find("orders-page") : find("order-dock")).append(find("orders"));
  if (next === "orders") loadOrders();
  if (next === "explore" && (previous !== next || !find("catalog").childElementCount)) openDiscovery();
}

document.querySelectorAll("[data-view]").forEach(node => node.onclick = () => showPage(node.dataset.view));
find("browse").onclick = () => showPage("explore");
find("header-location").onclick = () => {
  showPage("profile");
  find("delivery-settings").open = true;
  find("delivery-summary").focus();
};
find("edit-profile").onclick = () => {
  find("delivery-settings").open = true;
  find("delivery-form").elements.city.focus();
};
const profileForm = find("delivery-form");
for (const option of find("account").elements.city.options) make("option", option.textContent, profileForm.elements.city).value = option.value;
for (const [value, label] of Object.entries(diets)) make("option", label, profileForm.elements.diet).value = value;
profileForm.elements.city.onchange = () => {
  profileForm.elements.map_pin.value = "";
  find("delivery-feedback").textContent = "Enter a new pin for this city, or leave it blank for a city-centre estimate.";
};
find("header-cart").onclick = () => {
  find("cart-panel").scrollIntoView({block:"nearest"});
  find("cart-panel").focus({preventScroll:true});
};

function renderProfile(user) {
  const name = user.display_name || "Account";
  find("profile-name").textContent = name;
  find("header-name").textContent = name;
  const profileButton = find("header-name").closest("button");
  profileButton.title = name;
  profileButton.setAttribute("aria-label", "Profile and preferences" + (user.display_name ? " for " + name : ""));
  find("profile-email").textContent = user.email || "Evaluator account";
  const list = find("profile-preferences");
  list.replaceChildren();
  const fields = [
    ["City", user.city],
    ["Diet", diets[user.diet] || user.diet],
    ["Allergen restrictions", user.allergens.join(", ") || "None specified"],
    ["Default budget", money(user.budget)]
  ];
  for (const [label, value] of fields) {
    const row = make("div", "", list);
    make("dt", label, row);
    make("dd", value, row);
  }
}

async function boot() {
  if (!token) return;
  profile = await (await api("/api/me")).json();
  find("identity").textContent = profile.city;
  renderProfile(profile);
  showDelivery(profile.delivery);
  find("auth").hidden = true;
  find("workspace").hidden = false;
  find("nav").hidden = false;
  find("header-actions").hidden = false;
  find("logout").hidden = false;
  try { await refreshCart(); }
  catch (error) {
    find("items").replaceChildren();
    find("items").ariaBusy = "false";
    notice(find("items"), error.message, true);
  }
}

find("allergen-labels").textContent = allergenLabels.join(", ");
const password = find("account-password");
find("show-password").onclick = () => {
  password.type = password.type === "password" ? "text" : "password";
  const control = find("show-password");
  control.ariaLabel = password.type === "password" ? "Show characters" : "Hide characters";
  control.title = password.type === "password" ? "Show password" : "Hide password";
};

find("logout").onclick = async () => {
  try { await api("/api/logout", {}); }
  finally { sessionStorage.removeItem("twiggyToken"); location.reload(); }
};
find("locate").onclick = () => {
  const note = find("location-note");
  if (!navigator.geolocation) {
    note.textContent = "Location is unavailable. You can enter coordinates manually.";
    return;
  }
  navigator.geolocation.getCurrentPosition(({coords}) => {
    find("account").elements.map_pin.value = "";
    find("account").elements.lat.value = coords.latitude;
    find("account").elements.lng.value = coords.longitude;
    note.textContent = "Current location selected for delivery estimates.";
  }, () => { note.textContent = "Could not get your location. Enter coordinates or use the city centre."; });
};

find("toggle").onclick = () => {
  signup = !signup;
  find("signup").hidden = !signup;
  find("auth").classList.toggle("signing-up", signup);
  find("auth-title").textContent = signup ? "Make it yours." : "Welcome back.";
  find("auth-description").textContent = signup ? "Create your account and set your food preferences." : "Sign in to discover food that fits you.";
  find("account-action").textContent = signup ? "Create account" : "Sign in";
  find("toggle").textContent = signup ? "Back to sign in" : "Create an account";
  find("auth-switch-copy").textContent = signup ? "Already have an account?" : "New to Twiggy Genie?";
  find("auth-error").hidden = true;
  password.autocomplete = signup ? "new-password" : "current-password";
};

find("account").onsubmit = async (event) => {
  event.preventDefault();
  const form = Object.fromEntries(new FormData(event.target));
  const credentials = {email: form.email, password: form.password};
  const profile = {...credentials, display_name:form.display_name, diet:form.diet, city:form.city, budget:Number(form.budget),
    allergens:form.allergens.split(",").map((value) => value.trim()).filter(Boolean)};
  if (form.address.trim()) profile.address = form.address.trim();
  const action = find("account-action");
  const errorNotice = find("auth-error");
  errorNotice.hidden = true;
  action.disabled = true;
  find("toggle").disabled = true;
  action.textContent = signup ? "Creating account…" : "Signing in…";
  try {
    if (signup && Boolean(form.lat) !== Boolean(form.lng)) throw new Error("Enter both delivery coordinates.");
    if (signup && form.map_pin.trim()) profile.map_pin = form.map_pin.trim();
    else if (signup && form.lat && form.lng) Object.assign(profile, {lat:Number(form.lat), lng:Number(form.lng)});
    const result = await (await api(signup ? "/api/signup" : "/api/login", signup ? profile : credentials)).json();
    sessionStorage.setItem("twiggyToken", result.token);
    token = result.token;
    await boot();
  } catch (error) {
    errorNotice.textContent = error.message;
    errorNotice.hidden = false;
  } finally {
    action.disabled = false;
    find("toggle").disabled = false;
    action.textContent = signup ? "Create account" : "Sign in";
  }
};

function showDelivery(delivery) {
  if (!delivery) return;
  const form = find("delivery-form");
  form.elements.display_name.value = profile.display_name || "";
  form.elements.city.value = profile.city;
  form.elements.diet.value = profile.diet;
  form.elements.budget.value = profile.budget;
  form.elements.allergens.value = profile.allergens.join(", ");
  form.elements.address.value = delivery.address;
  form.elements.map_pin.value = delivery.basis === "delivery_point" ? delivery.lat + ", " + delivery.lng : "";
  find("delivery-summary").textContent = "Deliver to " + delivery.address +
    (delivery.basis === "city_centre" ? " · city-centre ETA" :
      delivery.basis === "outside_service_area" ? " · update required; city-centre ETA" : "");
  if (delivery.basis === "outside_service_area") {
    find("delivery-feedback").textContent = "Your previous pin is outside the service area. Save a point in your city to continue ordering.";
  }
}
find("delivery-locate").onclick = () => {
  const note = find("delivery-feedback");
  if (!navigator.geolocation) {
    note.textContent = "Paste your map pin or coordinates.";
    return;
  }
  navigator.geolocation.getCurrentPosition(({coords}) => {
    find("delivery-form").elements.map_pin.value = coords.latitude + ", " + coords.longitude;
    note.textContent = "Delivery point selected. Save to use it.";
  }, () => { note.textContent = "Location unavailable. Paste a map pin or coordinates."; });
};
find("delivery-form").onsubmit = async (event) => {
  event.preventDefault();
  if (busy) return;
  const form = Object.fromEntries(new FormData(event.target));
  const note = find("delivery-feedback");
  try {
    const editing = page === "profile";
    const delivery = {address:form.address.trim(), map_pin:form.map_pin.trim()};
    const body = editing ? {...delivery, display_name:form.display_name, city:form.city, diet:form.diet, budget:Number(form.budget),
      allergens:form.allergens.split(",").map(value => value.trim()).filter(Boolean)} : delivery;
    const result = await (await api(editing ? "/api/me/profile" : "/api/me/delivery", body)).json();
    profile = result;
    find("identity").textContent = profile.city;
    renderProfile(profile);
    if (editing) {
      history = [];
      find("catalog").replaceChildren();
    }
    pending = null;
    showDelivery(result.delivery);
    note.textContent = result.delivery.basis === "city_centre" ?
      "Saved. Delivery estimates still use the city centre until you add a pin." : "Saved. Delivery estimates now use this pin.";
    await refreshCart();
  } catch (error) {
    note.textContent = error.message;
  }
};
async function refreshCart() {
  try {
    renderCart(await (await api("/api/cart")).json());
  } catch (error) {
    cartDataStatus("Cart refresh failed.");
    throw error;
  }
}

function empty(parent, symbol, title, text) {
  const box = make("div", "", parent, "empty");
  icon(symbol, make("span", "", box, "empty-icon"));
  make("h3", title, box);
  make("p", text, box);
  return box;
}

function dishDetails(dish, parent) {
  const labels = make("div", "", parent, "badges");
  const kind = {veg:"Vegetarian", egg:"Egg", nonveg:"Non-veg"}[dish.veg_type];
  if (kind) make("span", kind, labels, "badge " + dish.veg_type);
  if (dish.jain_friendly) make("span", "Jain-friendly", labels, "badge veg");
  if (dish.spice_level != null) make("span", "Spice " + dish.spice_level + "/5", labels, "badge");
  if (dish.allergens?.length) make("p", "Catalog allergens: " + dish.allergens.join(", "), parent, "allergen-text");
}

function cartDataStatus(message) {
  const status = find("cart-data-status");
  status.textContent = message;
  status.hidden = !message;
}

function renderBudget(cart, budget) {
  const card = make("div", "", budget, "budget-card");
  const heading = make("div", "", card, "between");
  make("strong", "Cart budget", heading);
  if (validAmount(cart.spending_limit)) lastVerifiedLimit = cart.spending_limit;
  if (!validAmount(cart.spending_limit) || !validAmount(cart.total)) {
    make("span", validAmount(cart.spending_limit) ? money(cart.spending_limit) : "Unavailable", heading);
    const message = !validAmount(cart.spending_limit)
      ? (lastVerifiedLimit === null ? "Waiting for a verified spending limit." : "Last verified limit: " + money(lastVerifiedLimit) + " (may be out of date).")
      : "Cart usage is unavailable until the total is verified.";
    make("p", message, card, "muted").setAttribute("role", "status");
    return;
  }
  make("span", money(cart.total) + " of " + money(cart.spending_limit), heading);
  if (cart.spending_limit === 0) {
    const text = cart.total === 0 ? "No spending available for this cart." : money(cart.total) + " over budget";
    make("p", text, card, "muted");
    return;
  }
  const share = cart.total / cart.spending_limit;
  const meter = make("progress", "", card, share > 1 ? "over" : share >= .8 ? "near" : "");
  meter.setAttribute("aria-label", "Cart budget usage");
  meter.max = 1;
  meter.value = Math.min(share, 1);
  const remaining = cart.spending_limit - cart.total;
  const text = remaining < 0 ? money(-remaining) + " over budget" :
    money(remaining) + " remaining" + (share >= .8 ? " · near the limit" : "");
  make("p", text, card, "muted");
}

function renderCart(cart) {
  if (!Array.isArray(cart?.items)) {
    find("items").ariaBusy = "false";
    find("items").querySelector(".skeleton")?.remove();
    find("items").querySelector(".sr-only")?.remove();
    cartDataStatus("Cart update unavailable. Any cart details shown may be out of date.");
    return;
  }
  cartDataStatus("");
  cartSnapshot = JSON.stringify(cart.items.map(({id, quantity}) => [id, quantity]));
  find("workspace").classList.toggle("reviewing-order", Boolean(pending));
  const panel = find("items");
  panel.replaceChildren();
  panel.ariaBusy = "false";
  const count = cart.items.reduce((sum, item) => sum + item.quantity, 0);
  find("cart-count").textContent = count;
  find("cart-item-label").textContent = count === 1 ? "1 item" : count + " items";
  if (!cart.items.length) {
    const state = empty(panel, "bag", "Your cart is empty.", "Browse menus or ask Genie to find something you’ll love.");
    button(state, "Explore food", () => showPage("explore"));
  }
  for (const item of cart.items) {
    const row = make("div", "", panel, "cart-line");
    foodImage(row, undefined, "cart-image", item.name);
    const content = make("div", "", row, "cart-item-content");
    const details = make("div", "", content, "cart-item-detail");
    make("strong", item.name, details);
    make("p", item.restaurant, details, "muted");
    make("p", item.quantity + " × " + money(item.price) + (item.eta == null ? "" : " · " + item.eta + " min est."), details, "muted");
    const controls = make("div", "", content, "item-controls");
    const label = make("label", "Quantity", controls, "sr-only");
    const quantity = make("input", "", controls);
    quantity.id = "quantity-" + item.id;
    label.htmlFor = quantity.id;
    Object.assign(quantity, {type:"number", min:"1", max:"20", value:item.quantity});
    button(controls, "Update quantity", async () => {
      if (!quantity.checkValidity() || !Number(quantity.value)) throw new Error("Choose a quantity from 1 to 20.");
      await editCart({dish_id:item.id, action:"set", quantity:Number(quantity.value)});
    });
    button(controls, "Remove", () => editCart({dish_id:item.id, action:"remove"}));
  }

  const budget = find("budget");
  budget.replaceChildren();
  renderBudget(cart, budget);

  const settings = make("details", "", budget);
  make("summary", "Change cart budget", settings);
  const label = make("label", "New limit for this cart (₹)", settings);
  const amount = make("input", "", label);
  amount.type = "number";
  amount.min = "1";
  amount.max = "100000";
  const override = cart.restrictions?.budget_override;
  amount.value = validAmount(override) && override > 0 ? override : validAmount(cart.spending_limit) && cart.spending_limit > 0 ? cart.spending_limit : "";
  button(settings, "Confirm budget change", async () => {
    if (!amount.checkValidity() || !Number(amount.value)) throw new Error("Enter a valid budget.");
    const updated = await (await api("/api/cart/budget", {amount:Number(amount.value), confirm:true})).json();
    pending = null;
    renderCart(updated);
    if (validAmount(updated.spending_limit) && updated.spending_limit < Number(amount.value)) say("The earlier explicit spending limit still applies to this cart.");
  });
  const reset = make("details", "", budget);
  make("summary", "Start a new cart", reset);
  make("p", "Remove these items and cart-specific limits. Your profile stays in effect.", reset);
  button(reset, "Clear cart and start over", async () => {
    const updated = await (await api("/api/cart/reset", {})).json();
    pending = null;
    history = [];
    failedCartRequest = null;
    renderCart(updated);
  });

  const checkout = find("checkout");
  checkout.replaceChildren();
  if (!cart.items.length) return;
  const total = make("div", "", checkout, "checkout-total between");
  make("strong", "Total", total);
  make("strong", money(cart.total), total);
  if (pending) {
    const preview = make("div", "", checkout, "order-preview");
    make("h3", "Review your order", preview);
    if (pending.second) notice(preview, "Confirm the amount again to place your order.");
    const list = make("ul", "", preview);
    for (const item of pending.items) {
      const line = make("li", "", list);
      make("strong", item.quantity + " × " + item.name, line);
      dishDetails(item, line);
    }
    if (pending.delivery) make("p", "Deliver to " + pending.delivery.address, preview);
    const etas = pending.items.map(item => item.eta).filter(Number.isFinite);
    if (etas.length) make("p", "Longest item estimate: " + Math.max(...etas) + " min", preview);
    make("p", "Order total " + money(pending.total), preview, "preview-total");
    const actions = make("div", "", preview, "preview-actions");
    button(actions, pending.second ? "Confirm " + money(pending.total) + " again" : "Yes, place order",
      () => approve(pending.second), true);
    button(actions, "Decline", decline);
  } else {
    button(checkout, "Review order", async () => {
      pending = await (await api("/api/checkout/preview", {})).json();
      cartNotice("");
      await refreshCart();
    }, true);
  }
}

async function editCart(edit) {
  await api("/api/cart", edit);
  failedCartRequest = null;
  pending = null;
  await refreshCart();
  cartNotice(edit.action === "remove" ? "Item removed." : "Cart updated.");
}
async function decline() {
  if (!pending || busy) return;
  await api("/api/checkout/decline", {});
  pending = null;
  say("Order declined. Your cart is still here.");
  cartNotice("Order declined. Your cart is still here.");
  await refreshCart();
}
async function approve(second = false) {
  if (!pending || busy) return;
  const order = await (await api("/api/checkout/approve", {
    confirmation_id:pending.confirmation_id, confirm_high:second
  })).json();
  if (order.requires_extra_confirmation) {
    pending.second = true;
    const prompt = "Please confirm again before I place your " + money(pending.total) + " order.";
    say(prompt);
    speak(prompt);
  } else {
    pending = null;
    failedCartRequest = null;
    const receipt = "Order " + order.id + " placed.";
    say(receipt);
    speak(receipt);
    cartNotice(receipt);
    watch(order).catch((error) => say(error.message, "error"));
  }
  await refreshCart();
}
async function readLines(response, receive) {
  const reader = response.body.pipeThrough(new TextDecoderStream()).getReader();
  let buffer = "";
  for (;;) {
    const {done, value} = await reader.read();
    if (done) break;
    buffer += value;
    const lines = buffer.split("\n");
    buffer = lines.pop();
    for (const line of lines) if (line.trim()) receive(line);
  }
  if (buffer.trim()) receive(buffer);
}

const stages = ["PLACED", "ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY", "DELIVERED"];
const stageTitles = ["Placed", "Accepted", "Preparing", "Out for delivery", "Delivered"];

async function loadOrders() {
  const region = find("orders");
  if (!orderCards.size && !region.querySelector(".orders-loading")) {
    region.querySelector(".empty")?.remove();
    make("p", "Loading orders…", region, "orders-loading muted");
  }
  try {
    const orders = await (await api("/api/orders")).json();
    for (const order of orders) {
      if (!orderCards.has(order.id)) watch(order).catch(error => notice(region, error.message, true));
    }
    if (!orderCards.size && !region.querySelector(".empty")) empty(region, "receipt", "No orders yet", "Your orders and delivery updates will appear here.");
  } catch (error) {
    notice(region, error.message, true);
  } finally {
    region.querySelector(".orders-loading")?.remove();
  }
}

async function watch(order) {
  if (orderCards.has(order.id)) return;
  const orders = find("orders");
  orders.querySelector(".empty")?.remove();
  const region = make("div", "", orders, "order-card");
  orderCards.set(order.id, region);
  const heading = make("div", "", region, "between");
  const restaurants = [...new Set(order.items.map(item => item.restaurant).filter(Boolean))];
  make("h3", restaurants.join(" · ") || "Order", heading);
  make("strong", money(order.total), heading);
  const status = make("p", "", region, "order-status");
  const items = make("ul", "", region, "order-items");
  for (const item of order.items) make("li", item.quantity + " × " + item.name, items);
  if (order.delivery?.address) make("p", "Deliver to " + order.delivery.address, region, "muted");
  const timeline = make("ol", "", region, "timeline");
  timeline.ariaLabel = "Delivery progress";
  const cancel = button(region, "Cancel order", () => api("/api/orders/" + order.id + "/cancel", {}));
  function updateStatus(update) {
    const index = stages.indexOf(update.status);
    status.textContent = update.id + " · " + update.status.toLowerCase().replaceAll("_", " ");
    region.dataset.status = update.status;
    timeline.replaceChildren();
    timeline.hidden = index < 0;
    stageTitles.forEach((title, step) => {
      const milestone = make("li", "", timeline, step < index ? "done" : step === index ? "current" : "");
      const marker = make("span", "", milestone, "timeline-marker");
      marker.ariaHidden = "true";
      if (step < index) icon("check", marker);
      make("span", title, milestone);
      if (step === index) milestone.setAttribute("aria-current", "step");
    });
    cancel.hidden = !["PLACED", "ACCEPTED"].includes(update.status);
  }
  updateStatus(order);
  if (["DELIVERED", "CANCELLED"].includes(order.status)) return;
  await readLines(await api("/api/orders/" + order.id + "/events"), (line) => {
    if (!line.startsWith("data: ")) return;
    const update = JSON.parse(line.slice(6));
    if (region.dataset.status !== update.status) say(update.id + " · " + update.status.toLowerCase().replaceAll("_", " "), "trace");
    updateStatus(update);
  });
}

const toolLabels = {
  search_restaurants: "Finding restaurants",
  get_menu: "Checking the menu",
  add_to_cart: "Updating your cart",
  view_cart: "Checking your cart",
  preview_order: "Preparing your order preview",
  track_order: "Checking order status",
  cancel_order: "Cancelling the order"
};

function toolTrace(event) {
  const {log, follow} = revealMessages();
  const trace = make("details", "", log, "trace tool-trace");
  const summary = make("summary", "", trace);
  icon(event.ok === false ? "warning" : "check", summary);
  summary.append((toolLabels[event.name] || event.name.replaceAll("_", " ")) + (event.ok === false ? " · unavailable" : ""));
  make("p", event.name.replaceAll("_", " ") + " · " + (event.ok === false ? "Unavailable" : event.ok === true ? "Completed" : "Status unavailable"), trace);
  make("code", event.name, trace);
  if (follow) log.scrollTop = log.scrollHeight;
}

async function send(text, fromVoice = false) {
  if (!text.trim() || busy) return;
  const requestText = text.trim().toLowerCase();
  if (failedCartRequest === requestText) {
    say("That request already updated your cart. Review the cart or ask for a specific quantity change.", "error");
    return;
  }
  voiceTranscript = fromVoice;
  if (pending && /^(yes|haan|ha|हाँ|confirm|yes, place order)[.!]?$/i.test(text.trim())) {
    say(text, "user");
    await approve(pending.second);
    return;
  }
  if (pending && /^(no|no thanks|decline|nahi|नहीं)[.!]?$/i.test(text.trim())) {
    say(text, "user");
    await decline();
    return;
  }
  if (page === "explore") showPage("genie");
  busy = true;

  // A fresh instruction must produce its own preview before chat can approve it.
  pending = null;
  find("send").disabled = true;
  say(text, "user");
  history.push({role:"user", content:text});
  const {log} = revealMessages();
  const loading = make("p", "Genie is working…", log, "chat-loading");
  log.scrollTop = log.scrollHeight;
  let draft = null;
  let providerFailed = false;
  let replied = false;
  let interrupted = false;
  const beforeCart = cartSnapshot;
  try {
    await readLines(await api("/api/chat", {messages:history.slice(-20)}), (line) => {
      const event = JSON.parse(line);
      if (event.type === "tool") {
        loading.remove();
        toolTrace(event);
      }
      if (event.type === "provider_error") {
        providerFailed = true;
        if (event.cart_updated) failedCartRequest = requestText;
      }
      if (event.type === "cart") {
        pending = null;
        failedCartRequest = requestText;
        renderCart(event.cart);
      }
      if (event.type === "preview") {
        pending = event.preview;
        renderCart(event.preview);
      }
      if (event.type === "delta") {
        loading.remove();
        const {log, follow} = revealMessages();
        if (!draft) draft = make("p", "", log, "bubble");
        draft.textContent += event.text;
        if (follow) log.scrollTop = log.scrollHeight;
      }
      if (event.type === "reply") {
        replied = true;
        if (!providerFailed) failedCartRequest = null;
        loading.remove();
        if (draft && !/catalog cannot verify|cannot verify (?:that|your)/i.test(event.text)) draft.textContent = event.text;
        else {
          draft?.remove();
          say(event.text);
        }
        history.push({role:"assistant", content:event.text});
        speak(pending ? "Review your order. " + pending.items.map(item => item.quantity + " " + item.name).join(", ") +
          ". Total " + money(pending.total) + ". Say yes, then send the transcript to confirm." : event.text);
      }
    });
    if (!replied) throw new Error("Genie’s reply was interrupted. Review your cart before trying again.");
  } catch (error) {
    interrupted = true;
    failedCartRequest = requestText;
    throw error;
  } finally {
    loading.remove();
    try {
      await refreshCart();
      if (interrupted && beforeCart !== null && beforeCart === cartSnapshot) failedCartRequest = null;
    } finally {
      busy = false;
      find("send").disabled = false;
    }
  }
}

find("composer").onsubmit = (event) => {
  event.preventDefault();
  if (busy) return;
  const input = find("message");
  const fromVoice = input.dataset.voice === "true";
  delete input.dataset.voice;
  send(input.value, fromVoice).catch(error => {
    say(error.message, "error");
    if (page === "explore") cartNotice(error.message, true);
  });
  input.value = "";
};
find("prompts").onclick = (event) => {
  const prompt = event.target.closest("button");
  if (prompt) send(prompt.textContent.trim()).catch((error) => say(error.message, "error"));
};

find("message").addEventListener("keydown", (event) => {
  if (event.key !== "Enter" || event.shiftKey || event.isComposing) return;
  event.preventDefault();
  find("composer").requestSubmit(find("send"));
});
function voiceStatus(text) {
  const status = find("voice-status");
  status.hidden = false;
  status.textContent = text;
  status.classList.toggle("listening", text === "Listening…");
}
const recognition = window.SpeechRecognition || window.webkitSpeechRecognition;
if (recognition) {
  const control = find("voice");
  const input = find("message");
  let listening = false;
  try {
    const mic = new recognition();
    mic.lang = "en-IN";
    mic.continuous = false;
    mic.interimResults = false;
    mic.onresult = (event) => {
      const transcript = event.results?.[event.resultIndex || 0]?.[0]?.transcript?.trim();
      if (!transcript) {
        voiceStatus("No speech was detected. Try again or type your request.");
        return;
      }
      input.value = transcript;
      input.dataset.voice = "true";
      input.focus();
      voiceStatus("Review the transcript and select Send when ready.");
    };
    mic.onnomatch = () => voiceStatus("No speech was recognized. Try again or type your request.");
    mic.onerror = (event) => {
      listening = false;
      control.textContent = "Speak";
      const message = ["not-allowed", "service-not-allowed"].includes(event.error)
        ? "Microphone permission was denied. Allow it in your browser or type your request."
        : event.error === "no-speech" ? "No speech was detected. Try again or type your request."
        : event.error === "network" ? "Voice recognition failed because the speech service is unavailable. Try again in Edge or type your request."
        : event.error === "audio-capture" ? "No microphone was available. Check your input device and try again."
        : event.error === "aborted" ? "Listening stopped. Select Speak to start again."
        : "Voice recognition failed. Try again or type your request.";
      voiceStatus(message);
    };
    mic.onend = () => {
      listening = false;
      control.textContent = "Speak";
      if (find("voice-status").classList.contains("listening")) {
        voiceStatus("Listening stopped without a transcript. Select Speak to try again.");
      }
    };
    control.hidden = false;
    control.onclick = () => {
      if (busy) return;
      try {
        if (listening) {
          mic.stop();
          return;
        }
        window.speechSynthesis?.cancel();
        listening = true;
        control.textContent = "Stop";
        voiceStatus("Listening…");
        mic.start();
      } catch {
        listening = false;
        control.textContent = "Speak";
        voiceStatus("Could not start the microphone. Try again or type your request.");
      }
    };
  } catch {
    voiceStatus("Voice input is unavailable in this browser. Type your request instead.");
  }
} else {
  voiceStatus("Voice input is unavailable in this browser. Type your request instead.");
}

function openDiscovery() {
  const catalog = find("catalog");
  catalog.replaceChildren();
  catalog.scrollTop = 0;
  const hero = make("div", "", catalog, "hero explore-hero");
  const copy = make("div", "", hero, "hero-copy");
  make("h2", "What’s cooking today?", copy);
  make("p", "Discover meals that match your taste, preferences and budget.", copy);
  button(copy, "Ask Genie", () => showPage("genie"));
  const form = make("form", "", catalog, "filter-form");
  const search = make("div", "", form, "search-field");
  icon("search", search);
  const query = make("input", "", search);
  Object.assign(query, {name:"query", type:"search", placeholder:"Search restaurants or dishes"});
  query.ariaLabel = "Search restaurants or dishes";
  make("button", "Search", form, "primary").type = "submit";
  const more = make("details", "", form, "more-filters");
  make("summary", "Filters", more);
  const fields = make("div", "", more, "filter-fields");
  const inputs = [
    ["Max dish price (₹)", "max_price", 0, 100000, 1],
    ["Min rating", "min_rating", 0, 5, .1],
    ["Max delivery (min)", "max_eta", 1, 1440, 1],
    ["Max spice (1–5)", "spice_max", 1, 5, 1]
  ];
  for (const [title, name, min, max, step] of inputs) {
    const label = make("label", title, fields);
    Object.assign(make("input", "", label), {type:"number", name, min, max, step});
  }

  const active = make("div", "", catalog, "active-filters");
  active.hidden = true;
  const categoryHeading = make("h3", "Explore by cuisine", catalog, "catalog-heading");
  categoryHeading.hidden = true;
  const categoryList = make("div", "", catalog, "cuisine-list");
  const section = make("section", "", catalog, "restaurant-results");
  const resultsHeading = make("div", "", section, "between");
  make("h3", "Restaurants in " + profile.city, resultsHeading);
  const resultCount = make("span", "", resultsHeading, "muted");
  resultCount.setAttribute("role", "status");
  const results = make("div", "", section, "restaurant-grid");
  let category = "";
  let request = 0;
  let availableCuisines = [];

  async function searchRestaurants() {
    if (!form.reportValidity()) return;
    const current = ++request;
    const params = new URLSearchParams();
    for (const [name, value] of new FormData(form)) if (value.trim()) params.set(name, value.trim());
    if (category) params.set("cuisine", category);
    const filterNames = {query:"Search", cuisine:"Cuisine", max_price:"Max price", min_rating:"Min rating", max_eta:"Max delivery", spice_max:"Max spice"};
    active.replaceChildren();
    active.hidden = !params.size;
    for (const [name, value] of params) make("span", filterNames[name] + ": " + value, active, "badge");
    if (params.size) button(active, "Clear filters", () => {
      form.reset();
      category = "";
      searchRestaurants();
    });

    results.replaceChildren();
    resultCount.textContent = "Loading restaurants…";
    for (let i = 0; i < 3; i++) make("div", "", results, "skeleton restaurant-skeleton");
    try {
      const restaurants = await (await api("/api/restaurants" + (params.size ? "?" + params : ""))).json();
      if (current !== request || !results.isConnected) return;
      if (!params.size) availableCuisines = [...new Set(restaurants.map(restaurant => restaurant.cuisine))].sort();
      categoryList.replaceChildren();
      categoryHeading.hidden = !availableCuisines.length;
      for (const cuisine of availableCuisines) {
        const choice = button(categoryList, "", () => {
          category = category === cuisine ? "" : cuisine;
          searchRestaurants();
        });
        choice.ariaPressed = String(category === cuisine);
        foodImage(choice, cuisine);
        make("span", cuisine, choice);
      }
      results.replaceChildren();
      resultCount.textContent = restaurants.length + (restaurants.length === 1 ? " result" : " results");
      if (!restaurants.length) {
        empty(results, "search", "No matching restaurants are currently open.", "Try different filters or review your saved preferences.");
        return;
      }
      const usedArtwork = new Set();
      for (const restaurant of restaurants) {
        const card = make("article", "", results, "restaurant-card");
        const featured = representativeDish(restaurant.matches, usedArtwork);
        const image = foodImage(card, undefined, "restaurant-image", featured?.name, featured?.art);
        make("span", "Open", image, "open-status");
        const body = make("div", "", card, "restaurant-body");
        const line = make("div", "", body, "between");
        make("h4", restaurant.name, line);
        const rating = make("span", "", line, "rating");
        icon("star", rating);
        rating.append(String(restaurant.rating));
        make("p", restaurant.cuisine + (restaurant.min_eta == null ? "" : " · From " + restaurant.min_eta + " min"), body, "muted");
        const actions = make("div", "", body, "between");
        make("span", restaurant.matching_dishes + (restaurant.matching_dishes === 1 ? " matching dish" : " matching dishes"), actions, "match-count");
        const menu = button(actions, "Menu", () => openMenu(restaurant));
        menu.title = "View menu for " + restaurant.name;
        icon("arrow", menu);
      }
    } catch (error) {
      if (current !== request || !results.isConnected) return;
      results.replaceChildren();
      resultCount.textContent = "";
      notice(results, error.message, true);
    }
  }

  form.onsubmit = event => {
    event.preventDefault();
    searchRestaurants();
  };
  searchRestaurants();
}

async function openMenu(restaurant) {
  const catalog = find("catalog");
  catalog.replaceChildren();
  catalog.scrollTop = 0;
  const back = button(catalog, "Back to restaurants", openDiscovery);
  back.prepend(icon("back", back));
  back.className = "back-button";
  const cover = make("div", "", catalog, "menu-cover");
  foodImage(cover, undefined, "menu-image", representativeDish(restaurant.matches)?.name);
  const title = make("div", "", cover, "menu-title");
  make("p", restaurant.cuisine, title);
  make("h2", restaurant.name, title);
  make("p", "Rated " + restaurant.rating + (restaurant.min_eta == null ? "" : " · From " + restaurant.min_eta + " min"), title);
  make("h3", "Menu", catalog, "catalog-heading");
  const grid = make("div", "", catalog, "dish-grid");
  make("p", "Loading menu…", grid, "muted").setAttribute("role", "status");
  try {
    const dishes = await (await api("/api/restaurants/" + restaurant.id + "/menu")).json();
    grid.replaceChildren();
    if (!dishes.length) empty(grid, "utensils", "No matching dishes", "Try another restaurant or review your preferences.");
    for (const dish of dishes) {
      const card = make("article", "", grid, "dish-card cart-line");
      const content = make("div", "", card, "dish-content");
      const heading = make("div", "", content, "dish-heading");
      make("h4", dish.name, heading);
      if (Number.isFinite(dish.rating) && dish.rating >= 0 && dish.rating <= 5) {
        const rating = make("span", "", heading, "rating");
        icon("star", rating);
        rating.append(String(dish.rating));
        rating.setAttribute("aria-label", "Rated " + dish.rating + " out of 5");
      }
      const priceLine = make("div", "", content, "dish-price");
      make("strong", money(dish.price), priceLine);
      if (dish.eta != null) make("span", dish.eta + " min est.", priceLine, "muted");
      else if (dish.prep_minutes != null) make("span", dish.prep_minutes + " min prep", priceLine, "muted");
      dishDetails(dish, content);
      const side = make("div", "", card, "dish-side");
      foodImage(side, undefined, "dish-image", dish.name);
      button(side, "Add", () => editCart({dish_id:dish.id}));
    }
  } catch (error) {
    grid.replaceChildren();
    notice(grid, error.message, true);
  }
}

boot().catch(error => {
  sessionStorage.removeItem("twiggyToken");
  token = null;
  find("auth-error").textContent = error.message;
  find("auth-error").hidden = false;
});
