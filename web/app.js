const messages = document.querySelector("#messages");
const form = document.querySelector("#chat-form");
const question = document.querySelector("#question");
const inventory = document.querySelector("#inventory");
const inventorySearch = document.querySelector("#inventory-search");
const inventoryQuery = document.querySelector("#inventory-query");
const inventoryPrev = document.querySelector("#inventory-prev");
const inventoryNext = document.querySelector("#inventory-next");
const inventoryPage = document.querySelector("#inventory-page");
const inventoryPages = document.querySelector(".inventory-pages");
const inventoryRetry = document.querySelector("#inventory-retry");
const inventoryClear = document.querySelector("#inventory-clear");
const filters = [...document.querySelectorAll("[data-query]")];
const rankingList = document.querySelector("#ranking-list");
const rankingStatus = document.querySelector("#ranking-status");
const status = document.querySelector("#stock-status");
const send = document.querySelector("#send");
let stockEditable = false;
const mascot = document.querySelector("#mascota");
const chatMode = document.querySelector("#chat-mode");
const reset = document.querySelector("#reset");
const suggestionList = document.querySelector(".suggestions");
const defaultSuggestions = [...suggestionList.querySelectorAll("button")].map(button => button.textContent);
let context = [];
let previousHealth = "";
let busy = false;
let currentPage = 1;
let currentQuery = "";
let pendingInventory = 0;
let requestedPage = 1;
const quantity = new Intl.NumberFormat("es-PE", { maximumFractionDigits: 8 });

function element(tag, text, className) {
  const node = document.createElement(tag);
  if (text) node.textContent = text;
  if (className) node.className = className;
  return node;
}

function price(product) {
  return product.precio_centimos ? "S/ " + (product.precio_centimos / 100).toFixed(2) : "Precio por confirmar";
}

function productUse(product) {
  const details = element("details", "", "product-use");
  details.append(
    element("summary", "Uso del producto"),
    element("p", product.uso || "Consulta el envase o a un farmacéutico para confirmar el uso y la condición de venta."),
  );
  if (product.fuente_uso) {
    const source = element("a", product.uso ? "Ver fuente" : "Consultar fichas de DIGEMID");
    source.href = product.fuente_uso;
    source.target = "_blank";
    source.rel = "noopener noreferrer";
    details.append(source);
  }
  return details;
}

function appendMessage(text, { user = false, products = [], prevention_products = [], catalog_products = [], queried = false, mode, model, health, confirm_product = false } = {}) {
  const bubble = element("div", "", user ? "bubble user" : "bubble");
  bubble.append(element("span", user ? "Tú: " : "Asistente: ", "sr-only"), element("p", text));
  for (const [group, heading] of [
    [products, health ? "Productos sugeridos" : ""],
    [catalog_products, "Disponibles para consultar con un farmacéutico"],
    [prevention_products, "Apoyo para la prevención"],
  ]) {
    if (!group.length) continue;
    if (heading) bubble.append(element("strong", heading));
    const cards = element("div", "", "cards");
    for (const product of group) {
      const card = element("div", "", "card");
      if (confirm_product) {
        const confirm = element("button", "Confirmar", "quiet");
        confirm.type = "button";
        confirm.setAttribute("aria-label", "Confirmar " + product.nombre + ", código " + product.sku);
        confirm.addEventListener("click", () => ask("Confirmo el producto " + product.sku, product.sku));
        card.append(
          element("strong", product.nombre),
          element("p", product.presentacion + " · Código " + product.sku),
          confirm,
        );
        cards.append(card);
        continue;
      }
      const units = product.stock === 0 ? "Sin stock disponible" : "Stock: " + quantity.format(product.stock);
      card.append(
        element("strong", product.nombre),
        element("p", product.presentacion + " · " + price(product)),
        element("strong", units, product.stock ? "in-stock" : "out"),
        productUse(product),
      );
      cards.append(card);
    }
    bubble.append(cards);
  }
  const sources = [];
  if (mode === "ia") sources.push("Interpretado por " + model);
  if (mode === "respaldo") sources.push("Modelo no disponible · se usaron reglas");
  if (queried) sources.push("Datos de SQLite");
  if (sources.length) bubble.append(element("small", sources.join(" · "), "source"));
  messages.append(bubble);
  messages.scrollTop = messages.scrollHeight;
}

async function request(path, body) {
  const response = await fetch(path, body === undefined ? {} : {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body)
  });
  const data = await response.json();
  if (!response.ok) throw new Error(data.error || "No pude completar la consulta.");
  return data;
}

function showSuggestions(items) {
  suggestionList.replaceChildren(...items.map(text => {
    const button = element("button", text);
    button.type = "button";
    return button;
  }));
}

function startChat() {
  context = [];
  previousHealth = "";
  question.value = "";
  messages.replaceChildren();
  mascot.setAttribute("state", "greeting");
  showSuggestions(defaultSuggestions);
  appendMessage("¡Hola! Pregúntame por precios y stock o cuéntame qué molestia tienes para recibir orientación general.");
}

async function ask(text, confirmedSku = "") {
  if (!text.trim() || busy) return;
  busy = true;
  for (const button of [send, reset, ...suggestionList.querySelectorAll("button")]) button.disabled = true;
  question.value = "";
  appendMessage(text, { user: true });
  const pending = element("p", "Procesando consulta…", "bubble");
  messages.append(pending);
  mascot.setAttribute("state", "thinking");
  messages.scrollTop = messages.scrollHeight;
  try {
    const data = await request("/api/chat", {
      mensaje: text,
      contexto: context,
      consulta_salud_anterior: previousHealth,
      sku_confirmado: confirmedSku,
    });
    context = data.context;
    previousHealth = data.health_question || (data.health ? text : "");
    pending.remove();
    appendMessage(data.text, data);
    mascot.setAttribute("state", "answered");
    showSuggestions(data.followups ?? (data.products?.length ? ["¿Y el precio?", "¿Hay stock?"] : defaultSuggestions));
  } catch (error) {
    pending.remove();
    appendMessage("No pude consultar el inventario. " + error.message);
    mascot.setAttribute("state", "error");
  } finally {
    busy = false;
    for (const button of [send, reset, ...suggestionList.querySelectorAll("button")]) button.disabled = false;
    question.focus();
  }
}

mascot.addEventListener("mascota-activar", () => question.focus({ preventScroll: true }));

function renderProduct(product) {
  const row = element("article", "", "stock-row");
  const info = element("div");
  const stock = element("strong", "", "stock-availability");
  const reported = product.saldo_reportado ? element("p", "Saldo negativo en Excel: " + product.saldo_reportado) : null;
  function showStock(value) {
    stock.textContent = value ? "Stock: " + quantity.format(value) : "Sin stock disponible";
    stock.classList.toggle("out", value === 0);
    if (reported) reported.hidden = value !== 0;
  }
  showStock(product.stock);
  const availability = element("div", "", "stock-overview");
  availability.append(element("p", price(product), "product-price"), stock);
  info.append(
    element("h3", product.nombre, "product-name"),
    element("p", product.presentacion + " · Código " + product.sku, "product-meta"),
    availability,
  );
  if (reported) info.append(reported);
  const editor = element("form");
  const input = element("input");
  input.type = "number";
  input.min = "0";
  input.max = "100000";
  input.step = "any";
  input.required = true;
  input.value = product.stock;
  input.setAttribute("aria-label", "Stock de " + product.nombre);
  const save = element("button", "Guardar", "quiet");
  save.type = "submit";
  const saveFeedback = element("p", "", "stock-save-feedback");
  saveFeedback.setAttribute("role", "status");
  const editorFields = element("div", "", "stock-editor-fields");
  editorFields.append(input, save);
  editor.append(editorFields, saveFeedback);
  editor.addEventListener("submit", async event => {
    event.preventDefault();
    if (!editor.reportValidity()) return;
    input.readOnly = true;
    save.disabled = true;
    saveFeedback.classList.remove("error");
    saveFeedback.textContent = "Guardando existencias…";
    try {
      const data = await request("/api/stock", { sku: product.sku, stock: input.valueAsNumber });
      input.value = data.stock;
      showStock(data.stock);
      loadRanking();
      saveFeedback.textContent = "Stock actualizado a " + quantity.format(data.stock) + ".";
    } catch (error) {
      saveFeedback.classList.add("error");
      saveFeedback.textContent = "No pude guardar el stock. " + error.message;
    } finally {
      input.readOnly = false;
      save.disabled = false;
    }
  });
  const editDetails = element("details", "", "stock-editor");
  editDetails.append(element("summary", "Editar existencias"), editor);
  const actions = element("div", "", "stock-actions");
  actions.append(productUse(product));
  if (stockEditable) actions.append(editDetails);
  row.append(info, actions);
  return row;
}

async function loadInventory(page = 1, focusResults = false) {
  requestedPage = page;
  const requestId = ++pendingInventory;
  const params = new URLSearchParams({ pagina: page, q: currentQuery });
  inventoryRetry.hidden = true;
  inventory.setAttribute("aria-busy", "true");
  inventoryPrev.disabled = inventoryNext.disabled = true;
  status.className = "stock-status";
  status.textContent = "Buscando productos…";
  try {
    const data = await request("/api/inventario?" + params);
    if (requestId !== pendingInventory) return;
    currentPage = data.pagina;
    const count = data.total === 1 ? "1 producto" : quantity.format(data.total) + " productos";
    status.textContent = data.total
      ? (currentQuery ? count + " para «" + currentQuery + "»" : count + " en el inventario")
      : (currentQuery ? "No hay resultados para «" + currentQuery + "»." : "El inventario está vacío.");
    inventory.replaceChildren(...data.productos.map(renderProduct));
    inventoryPages.hidden = data.paginas < 2;
    inventoryPage.textContent = "Página " + data.pagina + " de " + data.paginas;
    inventoryPrev.disabled = data.pagina <= 1;
    inventoryNext.disabled = data.pagina >= data.paginas;
  } catch (error) {
    if (requestId !== pendingInventory) return;
    status.className = "stock-status error";
    status.textContent = "No pude cargar el inventario. Puedes reintentar la búsqueda.";
    inventoryRetry.hidden = false;
  } finally {
    if (requestId === pendingInventory) {
      inventory.setAttribute("aria-busy", "false");
      if (focusResults && (document.activeElement === document.body ||
          document.activeElement === inventoryRetry || inventoryPages.contains(document.activeElement))) {
        status.focus();
      }
    }
  }
}

function setInventoryQuery(value) {
  currentQuery = value;
  inventoryQuery.value = value;
  inventoryClear.hidden = !value;
  inventory.replaceChildren();
  inventoryPages.hidden = true;
  for (const button of filters) {
    button.setAttribute("aria-pressed", String(button.dataset.query === value));
  }
  loadInventory();
}

async function loadRanking() {
  try {
    const products = await request("/api/ranking");
    rankingList.replaceChildren(...products.map(product => {
      const item = element("li");
      const link = element("a", product.nombre);
      link.href = "#productos";
      link.addEventListener("click", () => setInventoryQuery(product.sku));
      item.append(link, element("span", quantity.format(product.stock) + " en stock · " + price(product)));
      return item;
    }));
    rankingStatus.textContent = products.length ? "" : "No hay productos con stock.";
  } catch {
    rankingStatus.textContent = "No se pudo cargar el ranking.";
  }
}

form.addEventListener("submit", event => {
  event.preventDefault();
  ask(question.value);
});
suggestionList.addEventListener("click", event => {
  const button = event.target.closest("button");
  if (button) ask(button.textContent);
});
reset.addEventListener("click", () => {
  startChat();
  question.focus();
});
inventorySearch.addEventListener("submit", event => {
  event.preventDefault();
  setInventoryQuery(inventoryQuery.value.trim());
});
for (const button of filters) {
  button.addEventListener("click", () => setInventoryQuery(button.dataset.query));
}
inventoryPrev.addEventListener("click", () => loadInventory(currentPage - 1, true));
inventoryNext.addEventListener("click", () => loadInventory(currentPage + 1, true));
inventoryRetry.addEventListener("click", () => loadInventory(requestedPage, true));
inventoryClear.addEventListener("click", () => {
  inventoryQuery.focus();
  setInventoryQuery("");
});
startChat();
loadRanking();
request("/api/config").then(({ model, provider, stock_editable }) => {
  stockEditable = stock_editable === true;
  if (model) {
    const label = { gemini: "Gemini", groq: "Groq" }[provider] ?? "Ollama";
    chatMode.textContent = label + " · " + model;
  } else {
    chatMode.textContent = "Modo reglas";
  }
}).catch(() => {}).finally(() => loadInventory(requestedPage));
