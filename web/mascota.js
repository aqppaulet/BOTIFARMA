(() => {
  "use strict";

  const messages = {
    idle: "¿Te ayudo con una consulta?",
    greeting: "¡Hola! Soy el asistente de Farmacia María Victoria. ¿En qué puedo ayudarte?",
    thinking: "Un momento, estoy revisando tu consulta…",
    answered: "Aquí estoy si necesitas otra cosa.",
    error: "No pude completar la consulta. Inténtalo de nuevo."
  };

  class FarmaciaMascota extends HTMLElement {
    static observedAttributes = ["state", "image-src"];

    connectedCallback() {
      if (this.shadowRoot) return;
      this.attachShadow({ mode: "open" }).innerHTML = `
        <style>
          :host { display:block; width:min(100%,var(--mascota-width,220px)); color:#fff; font:500 14px/1.45 system-ui,sans-serif; text-align:center; }
          .message { min-height:3em; display:grid; place-items:center; position:relative; margin:0; padding:.72em .9em; border:1px solid #b9d2ff; background:#fff; color:#001860; border-radius:1em; box-shadow:0 7px 18px #00186020; }
          .message::after { content:""; position:absolute; bottom:-6px; left:calc(50% - 6px); width:10px; height:10px; background:inherit; border-right:1px solid #b9d2ff; border-bottom:1px solid #b9d2ff; rotate:45deg; }
          button { display:grid; justify-items:center; width:100%; padding:.7rem .25rem .25rem; border:0; border-radius:1rem; background:transparent; color:inherit; cursor:pointer; font:inherit; }
          button:focus-visible { outline:3px solid #b9d2ff; outline-offset:3px; }
          .stage { display:block; width:min(100%,var(--mascota-character-width,186px)); aspect-ratio:4/5; position:relative; overflow:hidden; isolation:isolate; mask-image:linear-gradient(#000 90%,transparent); }
          .figure { position:absolute; inset:0 0 auto; width:100%; aspect-ratio:2/3; transform-origin:50% 60%; animation:arrive .55s ease-out both; }
          .figure img { position:absolute; inset:0; width:100%; height:100%; pointer-events:none; }
          .body { clip-path:polygon(0 0,100% 0,100% 100%,0 100%,0 40%,10.5% 40%,17.5% 38.8%,26% 30.7%,26% 20%,0 20%); }
          .hand { clip-path:polygon(0 20%,26% 20%,26% 30.7%,17.8% 39.1%,10.5% 40.2%,0 40.2%); transform-origin:13.7% 37.7%; animation:wave 1.2s .35s ease-in-out both; }
          .label { min-height:38px; display:grid; place-items:center; padding:.4em 1em; border:1px solid #b9d2ff; border-radius:999px; background:#dce9ff; color:#001860; font-weight:650; }
          .wave .hand { animation:wave-again 1.05s ease-in-out both; }
          .wave .figure { animation:lean .68s ease-out both; }
          .nod .figure { animation:nod .72s ease-in-out both; }
          :host([state="thinking"]) .figure { animation:wait 1.45s ease-in-out 3; }
          @keyframes arrive { from { opacity:.2; transform:translateY(12px) scale(.96); } to { opacity:1; transform:none; } }
          @keyframes wave { 26%,63% { transform:rotate(-12deg); } 46%,83% { transform:rotate(8deg); } }
          @keyframes wave-again { 26%,63% { transform:rotate(-12deg); } 46%,83% { transform:rotate(8deg); } }
          @keyframes lean { 45% { transform:translateY(-4px) rotate(-2deg); } }
          @keyframes nod { 30% { transform:translateY(3px) rotate(3deg) scaleY(.99); } 67% { transform:translateY(-3px) rotate(-1deg); } }
          @keyframes wait { 50% { transform:translateY(-4px) rotate(-2deg); } }
          @media(prefers-reduced-motion:reduce) { *,*::before,*::after { animation:none!important; transition:none!important; } }
        </style>
        <p class="message" role="status" aria-live="polite" aria-atomic="true"></p>
        <button type="button" aria-label="Saludar a la mascota y empezar una consulta">
          <span class="stage" aria-hidden="true"><span class="figure"><img class="body" alt="" width="480" height="720"><img class="hand" alt="" width="480" height="720"></span></span>
          <span class="label">Saludar</span>
        </button>`;

      this.button = this.shadowRoot.querySelector("button");
      this.message = this.shadowRoot.querySelector(".message");
      this.layers = this.shadowRoot.querySelectorAll("img");
      this.button.addEventListener("click", () => {
        this.setAttribute("state", "greeting");
        this.animateReaction("wave");
        this.dispatchEvent(new CustomEvent("mascota-activar", { bubbles: true, composed: true }));
      });
      this.update();
      if (this.getAttribute("state") === "greeting") this.animateReaction("wave");
    }

    attributeChangedCallback(_name, previous, next) {
      if (!this.button || previous === next) return;
      this.update();
      if (this.getAttribute("state") === "answered") this.animateReaction("nod");
    }

    update() {
      const state = this.getAttribute("state");
      this.message.textContent = messages[state] || messages.idle;
      this.shadowRoot.querySelector(".label").textContent = state === "greeting" ? "¡Hola!" : "Saludar";
      const src = this.getAttribute("image-src") || "/mascota-farmacia.webp";
      for (const layer of this.layers) if (layer.getAttribute("src") !== src) layer.src = src;
    }

    animateReaction(reaction) {
      this.button.classList.remove("wave", "nod");
      void this.button.offsetWidth;
      this.button.classList.add(reaction);
    }
  }

  if (!customElements.get("farmacia-mascota")) customElements.define("farmacia-mascota", FarmaciaMascota);
})();
