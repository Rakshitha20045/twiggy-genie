const paths = {
  sparkles: '<path d="M9.5 3 11 8l5 1.5-5 1.5-1.5 5L8 11 3 9.5 8 8zM18 12l1.1 3.9L23 17l-3.9 1.1L18 22l-1.1-3.9L13 17l3.9-1.1zM19 2v6m-3-3h6"/>',
  compass: '<circle cx="12" cy="12" r="9"/><path d="m16 8-2.2 5.8L8 16l2.2-5.8z"/>',
  receipt: '<path d="M5 3l2 2 2-2 3 2 3-2 2 2 2-2v18l-2-2-2 2-3-2-3 2-2-2-2 2zM9 9h6m-6 4h6"/>',
  bag: '<path d="M5 8h14l1 12H4zM9 9V6a3 3 0 0 1 6 0v3"/>',
  pin: '<path d="M20 10c0 5-8 11-8 11S4 15 4 10a8 8 0 1 1 16 0z"/><circle cx="12" cy="10" r="2.5"/>',
  user: '<circle cx="12" cy="8" r="3.4"/><path d="M5 20v-2a5 5 0 0 1 5-5h4a5 5 0 0 1 5 5v2"/>',
  eye: '<path d="M2 12s3.5-6 10-6 10 6 10 6-3.5 6-10 6-10-6-10-6z"/><circle cx="12" cy="12" r="2.5"/>',
  arrow: '<path d="M4 12h15m-6-6 6 6-6 6"/>',
  back: '<path d="M20 12H5m6 6-6-6 6-6"/>',
  up: '<path d="M12 20V4m-6 6 6-6 6 6"/>',
  flame: '<path d="M12 22a7 7 0 0 0 7-7c0-4-3-7-4-8 0 3-2 4-2 4 1-5-3-9-3-9 0 6-5 8-5 13a7 7 0 0 0 7 7z"/><path d="M12 22a3 3 0 0 0 3-3c0-2-3-4-3-4s-3 2-3 4a3 3 0 0 0 3 3z"/>',
  clock: '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/>',
  mic: '<rect x="9" y="3" width="6" height="12" rx="3"/><path d="M5 11v1a7 7 0 0 0 14 0v-1m-7 8v3m-3 0h6"/>',
  warning: '<path d="M10.3 4.6 2.5 18a1.7 1.7 0 0 0 1.5 2.5h16a1.7 1.7 0 0 0 1.5-2.5L13.7 4.6a2 2 0 0 0-3.4 0zM12 9v4m0 3v.1"/>',
  check: '<path d="m5 12 4 4L19 6"/>',
  search: '<circle cx="10.5" cy="10.5" r="5.5"/><path d="m15 15 5 5"/>',
  star: '<path d="m12 3 2.8 5.7 6.2.9-4.5 4.4 1.1 6.2-5.6-3-5.6 3 1.1-6.2L3 9.6l6.2-.9z"/>',
  utensils: '<path d="M4 3v6a3 3 0 0 0 6 0V3M7 3v18m12 0V3c-2 1-4 4-4 8v2h4"/>',
};

export function icon(name, parent) {
  const node = document.createElement("span");
  node.className = "icon";
  node.setAttribute("aria-hidden", "true");
  node.innerHTML = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round">' + paths[name] + '</svg>';
  parent.append(node);
  return node;
}

document.querySelectorAll("[data-icon]").forEach(node => icon(node.dataset.icon, node));

export const cuisineArt = {
  "South Indian": "south-indian", Chinese: "chinese", "Street Food": "street-food",
  Healthy: "healthy", "North Indian": "north-indian", Seafood: "seafood",
  Biryani: "biryani", Desserts: "desserts"
};

export const diets = {veg:"Vegetarian", jain:"Jain", eggetarian:"Eggetarian", nonveg:"Non-vegetarian"};
export const allergenLabels = ["dairy", "egg", "gluten", "peanut", "shellfish", "soy", "tree nut"];

const dishArt = {
  "Dal Makhani": "dal-makhani",
  "Chole Bhature": "chole-bhature",
  "Aloo Paratha": "aloo-paratha",
  "Jeera Rice": "jeera-rice",
  "Idli Sambar": "idli-sambar",
  "Medu Vada": "medu-vada",
  "Rava Upma": "rava-upma",
  "Lemon Rice": "lemon-rice",
  "Veg Manchurian": "veg-manchurian",
  "Chilli Paneer": "chilli-paneer",
  "Schezwan Fried Rice": "schezwan-fried-rice",
  "Kung Pao Chicken": "kung-pao-chicken",
  "Pav Bhaji": "pav-bhaji",
  "Bhel Puri": "bhel-puri",
  "Pani Puri": "pani-puri",
  "Vada Pav": "vada-pav",
  "Paneer Butter Masala": "north-indian",
  "Masala Dosa": "south-indian",
  "Mysore Masala Dosa": "south-indian",
  "Veg Hakka Noodles": "chinese",
  "Quinoa Salad": "healthy",
  "Veg Dum Biryani": "biryani",
  "Fish Fry": "seafood",
  "Gulab Jamun": "desserts"
};

function artworkForDish(name) {
  return dishArt[name?.split(" (")[0]];
}

const artworkVariants = {
  "chole-bhature": ["chole-bhature", "chole-bhature-2", "chole-bhature-3", "chole-bhature-4", "chole-bhature-5"]
};

export function representativeDish(matches, usedArtwork = new Set()) {
  const options = [];
  for (const dish of matches || []) {
    const art = artworkForDish(dish.name);
    if (!art) continue;
    for (const variant of artworkVariants[art] || [art]) {
      options.push({name: dish.name, art: variant});
    }
  }
  const selected = options.find(option => !usedArtwork.has(option.art)) || options[0];
  if (selected) usedArtwork.add(selected.art);
  return selected;
}

export function spokenReply(text) {
  return text
    .replace(/\\([*#_])/g, "$1")
    .replace(/!\[([^\]]*)\]\([^)]+\)/g, "$1")
    .replace(/\[([^\]]+)\]\([^)]+\)/g, "$1")
    .replace(/^\s{0,3}#{1,6}\s+/gm, "")
    .replace(/^\s*(?:[-+*]|\d+[.)])\s+/gm, "")
    .replace(/[*~`]+|_{2,}/g, "")
    .replace(/(?<!\w)_|_(?!\w)/g, "")
    .replace(/\s+/g, " ")
    .trim();
}

export function foodImage(parent, cuisine, className = "", dishName, illustration) {
  const frame = document.createElement("span");
  frame.className = "food-image " + className;
  parent.append(frame);
  const dishImage = illustration || artworkForDish(dishName);
  const art = dishImage || cuisineArt[cuisine];
  if (art) {
    const image = new Image();
    image.loading = "lazy";
    image.decoding = "async";
    image.alt = dishImage ? "Illustrative " + dishName.split(" (")[0] : "Illustrative " + cuisine + " food";
    image.src = "/static/food/" + art + ".jpg";
    image.addEventListener("error", () => image.remove(), {once:true});
    frame.append(image);
  }
  icon("utensils", frame);
  return frame;
}

