const find = (id) => document.getElementById(id);
let token = sessionStorage.getItem("twiggyToken");
let signup = false, busy = false, pending = null, history = [];
const money = (amount) => new Intl.NumberFormat("en-IN", {style:"currency",currency:"INR",maximumFractionDigits:0}).format(amount);
const make = (tag, text, parent, className) => {
  const node = document.createElement(tag);
  node.textContent = text;
  if (className) node.className = className;
  parent.append(node);
  return node;
};
const button = (parent, text, action, primary = false) => {
  const node = make("button", text, parent, primary ? "primary" : "");
  node.onclick = async () => {
    if (node.disabled) return;
    node.disabled = true;
    try { await action(); }
    catch (error) { say(error.message, "error"); }
    finally { node.disabled = false; }
  };
  return node;
};
async function api(path, body) {
  const headers = token ? {Authorization: "Bearer " + token} : {};
  if (body !== undefined) headers["Content-Type"] = "application/json";
  const response = await fetch(path, {headers, method:body === undefined ? "GET" : "POST", body:JSON.stringify(body)});
  if (!response.ok) {
    const data = await response.json();
    throw new Error(typeof data.detail === "string" ? data.detail : "Check the form and try again.");
  }
  return response;
}
function say(text, role = "") {
  const log = find("messages");
  make("p", text, log, role === "trace" ? "trace" : "bubble " + role);
  log.scrollTop = log.scrollHeight;
}
async function boot() {
  if (!token) return;
  const user = await (await api("/api/me")).json();
  find("identity").textContent = user.city + " · " + user.diet;
  find("auth").hidden = true;
  find("workspace").hidden = false;
  find("logout").hidden = false;
  await refreshCart();
}
find("logout").onclick = () => {sessionStorage.removeItem("twiggyToken"); location.reload();};
find("toggle").onclick = () => {
  signup = !signup;
  find("signup").hidden = !signup;
  find("account-action").textContent = signup ? "Create account" : "Sign in";
  find("toggle").textContent = signup ? "Back to sign in" : "Create an account";
};
find("account").onsubmit = async (event) => {
  event.preventDefault();
  const form = Object.fromEntries(new FormData(event.target));
  const credentials = {email: form.email, password: form.password};
  const profile = {...credentials, diet:form.diet, city:form.city, budget:Number(form.budget),
    allergens:form.allergens.split(",").map((value) => value.trim()).filter(Boolean)};
  if (form.address.trim()) profile.address = form.address.trim();
  try {
    const result = await (await api(signup ? "/api/signup" : "/api/login", signup ? profile : credentials)).json();
    sessionStorage.setItem("twiggyToken", result.token);
    token = result.token;
    await boot();
  } catch (error) { find("auth-error").textContent = error.message; }
};
async function refreshCart() {
  const cart = await (await api("/api/cart")).json();
  const panel = find("items");
  panel.replaceChildren();
  if (!cart.items.length) make("p", "Your cart is empty.", panel);
  for (const item of cart.items) {
    const row = make("div", "", panel, "cart-line");
    const details = make("div", "", row);
    make("strong", item.name, details);
    make("div", item.quantity + " × " + money(item.price) + " · " + item.eta + " min est.", details);
    button(row, "Remove", () => editCart({dish_id:item.id, action:"remove"}));
  }
  const checkout = find("checkout");
  checkout.replaceChildren();
  if (!cart.items.length) return;
  make("p", "Total " + money(cart.total), checkout);
  if (pending) {
    make("p", pending.second ? "Confirm the amount again to place your order." : "Review the items and total above before placing your order.", checkout);
    button(checkout, pending.second ? "Confirm " + money(cart.total) + " again" : "Yes, place order",
      () => approve(pending.second), true);
  } else {
    button(checkout, "Review order", async () => {
      pending = await (await api("/api/checkout/preview", {})).json();
      await refreshCart();
    }, true);
  }
}
async function editCart(edit) {
  await api("/api/cart", edit);
  pending = null;
  await refreshCart();
}
async function approve(second = false) {
  if (!pending || busy) return;
  const order = await (await api("/api/checkout/approve", {
    confirmation_id:pending.confirmation_id, confirm_high:second
  })).json();
  if (order.requires_extra_confirmation) {
    pending.second = true;
    say("Please confirm again before I place your " + money(pending.total) + " order.");
  } else {
    pending = null;
    say("Order " + order.id + " placed.");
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
async function watch(order) {
  const region = make("div", "", find("orders"));
  const status = make("p", order.id + " · " + order.status, region);
  const cancel = button(region, "Cancel order", () => api("/api/orders/" + order.id + "/cancel", {}));
  await readLines(await api("/api/orders/" + order.id + "/events"), (line) => {
    if (!line.startsWith("data: ")) return;
    const update = JSON.parse(line.slice(6));
    status.textContent = update.id + " · " + update.status.toLowerCase().replaceAll("_", " ");
    cancel.hidden = !["PLACED","ACCEPTED"].includes(update.status);
  });
}
async function send(text) {
  if (!text.trim() || busy) return;
  if (pending && /^(yes|haan|ha|हाँ|confirm|yes, place order)[.!]?$/i.test(text.trim())) {
    say(text, "user");
    await approve(pending.second);
    return;
  }
  busy = true;
  // A fresh instruction must produce its own preview before chat can approve it.
  pending = null;
  find("send").disabled = true;
  say(text, "user");
  history.push({role:"user", content:text});
  try {
    await readLines(await api("/api/chat", {messages:history.slice(-20)}), (line) => {
      const event = JSON.parse(line);
      if (event.type === "tool") say(event.name.replaceAll("_", " "), "trace");
      if (event.type === "preview") pending = event.preview;
      if (event.type === "reply") {
        say(event.text);
        history.push({role:"assistant", content:event.text});
        if (find("voice").dataset.active && "speechSynthesis" in window) {
          speechSynthesis.speak(new SpeechSynthesisUtterance(event.text));
        }
      }
    });
  } finally {
    busy = false;
    find("send").disabled = false;
    await refreshCart();
  }
}
find("composer").onsubmit = (event) => {
  event.preventDefault();
  if (busy) return;
  const input = find("message");
  send(input.value).catch((error) => say(error.message, "error"));
  input.value = "";
};
find("prompts").onclick = (event) => {
  if (event.target.tagName === "BUTTON") send(event.target.textContent).catch((error) => say(error.message, "error"));
};
const recognition = window.SpeechRecognition || window.webkitSpeechRecognition;
if (recognition) {
  const mic = new recognition();
  mic.lang = "en-IN";
  mic.onresult = (event) => send(event.results[0][0].transcript).catch((error) => say(error.message,"error"));
  mic.onerror = () => say("Voice input is unavailable. You can type your request.", "error");
  find("voice").hidden = false;
  find("voice").onclick = () => {find("voice").dataset.active = "true"; mic.start();};
}
find("browse").onclick = async () => {
  const catalog = find("catalog");
  catalog.hidden = !catalog.hidden;
  if (catalog.hidden) return;
  try {
    const restaurants = await (await api("/api/restaurants")).json();
    catalog.replaceChildren();
    if (!restaurants.length) make("p","No matching restaurants are currently open.",catalog);
    for (const restaurant of restaurants) {
      const row = make("div","",catalog,"cart-line");
      make("span", restaurant.name + " · " + restaurant.cuisine, row);
      button(row, "Menu", async () => {
        const dishes = await (await api("/api/restaurants/" + restaurant.id + "/menu")).json();
        catalog.replaceChildren();
        button(catalog, "Back to restaurants", async () => {catalog.hidden=true; await find("browse").onclick();});
        for (const dish of dishes) {
          const item = make("div","",catalog,"cart-line");
          make("span", dish.name + " · " + money(dish.price) + " · " + dish.eta + " min",item);
          button(item,"Add",() => editCart({dish_id:dish.id}));
        }
      });
    }
  } catch (error) { say(error.message, "error"); }
};
boot().catch(() => {sessionStorage.removeItem("twiggyToken"); token = null;});
