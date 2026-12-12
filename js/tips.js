// Salvo Command: tips for the developer, in the iPhone app only (never on the website). Six optional tips,
// sold as consumable in-app purchases through Apple. A tip unlocks nothing: the app says thank you.
// Any element with data-tip-open becomes a "Leave a tip" button inside the app (it stays hidden on the
// website); tapping it opens a dialog with the tips and the App Store's prices.
(function () {
  "use strict";
  var APP = "Salvo Command";
  var KEYS = ["small", "medium", "large", "generous", "huge", "massive"];
  var NAMES = { small: "Small tip", medium: "Medium tip", large: "Large tip", generous: "Generous tip", huge: "Huge tip", massive: "Massive tip" };
  var IDS = KEYS.map(function (k) { return "com.playbyear.salvocommand.tip." + k; });
  var state = { list: null, loading: false, busy: false, msg: "" };
  var box = null, opener = null;

  function plugin() {
    try {
      var C = window.Capacitor;
      return C && C.isNativePlatform && C.isNativePlatform() && C.Plugins && C.Plugins.NativePurchases || null;
    } catch (e) { return null; }
  }
  function esc(s) { return String(s == null ? "" : s).replace(/[&<>"']/g, function (c) { return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]; }); }

  var css = "[data-tip-open]{display:none!important}" +
    "html.tips-on [data-tip-open]{display:inline-block!important}" +
    ".tipdlg{position:fixed;inset:0;z-index:2147483000;background:rgba(0,0,0,.55);display:flex;align-items:center;justify-content:center;padding:16px}" +
    ".tipdlg .tipbox{color-scheme:light dark;background:Canvas;color:CanvasText;max-width:480px;width:100%;max-height:92vh;overflow:auto;border-radius:16px;padding:20px 20px 16px;font:inherit;line-height:1.45}" +
    ".tipdlg h2{margin:0 0 8px;font-size:1.5em}" +
    ".tipdlg p{margin:0 0 12px}" +
    ".tipdlg .tipgrid{display:grid;grid-template-columns:1fr 1fr;gap:10px;margin:8px 0 12px}" +
    ".tipdlg button{font:inherit;font-weight:700;min-height:48px;border-radius:12px;padding:10px 12px;cursor:pointer;border:2px solid CanvasText;background:CanvasText;color:Canvas}" +
    ".tipdlg button.tipclose{background:transparent;color:CanvasText;width:100%}" +
    ".tipdlg button[disabled]{opacity:.5}" +
    ".tipdlg .tipmsg{font-weight:700}";

  function render() {
    if (!box) return;
    var L = state.list, dis = state.busy ? " disabled" : "", body;
    if (L === null) body = "<p>Loading the tips from the App Store.</p>";
    else if (L === false) body = "<p>Tips couldn't be loaded. Check your internet connection and try again.</p><button type=\"button\" class=\"tipclose\" data-tip-retry>Try again</button>";
    else body = "<div class=\"tipgrid\">" + L.map(function (p) {
      var k = KEYS[IDS.indexOf(p.identifier)];
      return "<button type=\"button\" data-tip-buy=\"" + esc(p.identifier) + "\"" + dis + ">" + esc(NAMES[k]) + ", " + esc(p.priceString || "") + "</button>";
    }).join("") + "</div>";
    box.querySelector(".tipbody").innerHTML =
      (state.msg ? "<p class=\"tipmsg\" id=\"tipmsg\" tabindex=\"-1\">" + esc(state.msg) + "</p>" : "") + body +
      "<p>Tips are optional and don't unlock anything. Apple handles the payment.</p>";
  }

  function load() {
    var P = plugin();
    if (!P || state.loading) return;
    state.loading = true;
    Promise.resolve().then(function () { return P.getProducts({ productIdentifiers: IDS, productType: "inapp" }); })
      .then(function (r) {
        var got = (r && r.products) || [];
        var list = IDS.map(function (id) { return got.filter(function (p) { return p.identifier === id; })[0]; }).filter(Boolean);
        state.list = list.length ? list : false;
      })
      .catch(function () { state.list = false; })
      .then(function () { state.loading = false; render(); });
  }

  function buy(id) {
    var P = plugin();
    if (!P || state.busy || IDS.indexOf(id) < 0) return;
    state.busy = true; state.msg = ""; render();
    Promise.resolve().then(function () { return P.purchaseProduct({ productIdentifier: id, productType: "inapp", quantity: 1 }); })
      .then(function () {
        state.msg = "Thank you! Your tip means a lot, and it helps keep " + APP + " growing.";
        try { localStorage.setItem("playbyear-tips", String((+localStorage.getItem("playbyear-tips") || 0) + 1)); } catch (e) {}
      })
      .catch(function (e) {
        var m = String((e && (e.message || e.errorMessage)) || e || "");
        state.msg = /cancel/i.test(m) ? "Tip cancelled. You weren't charged."
          : /pending/i.test(m) ? "Your tip is waiting for approval. Thank you!"
          : "The tip didn't go through, and you weren't charged. Please try again later.";
      })
      .then(function () {
        state.busy = false; render();
        var m = box && box.querySelector("#tipmsg");
        if (m) m.focus();
      });
  }

  function others(on) {
    Array.prototype.forEach.call(document.body.children, function (el) {
      if (el === box) return;
      if (on) { if (el.dataset.tipInert) { el.removeAttribute("inert"); el.removeAttribute("aria-hidden"); delete el.dataset.tipInert; } }
      else if (!el.hasAttribute("inert")) { el.setAttribute("inert", ""); el.setAttribute("aria-hidden", "true"); el.dataset.tipInert = "1"; }
    });
  }

  function open(from) {
    if (!plugin() || box) return;
    opener = from || document.activeElement;
    state.msg = "";
    box = document.createElement("div");
    box.className = "tipdlg";
    box.innerHTML = "<div class=\"tipbox\" role=\"dialog\" aria-modal=\"true\" aria-labelledby=\"tiphead\">" +
      "<h2 id=\"tiphead\" tabindex=\"-1\">Leave a tip</h2>" +
      "<p>" + esc(APP) + " is made by one developer. It's free, with no ads, and tips help pay for new features, new sounds and more games.</p>" +
      "<div class=\"tipbody\" aria-live=\"polite\"></div>" +
      "<button type=\"button\" class=\"tipclose\" data-tip-close>Close</button></div>";
    document.body.appendChild(box);
    others(false);
    if (state.list === false) state.list = null;
    render();
    if (state.list === null) load();
    box.querySelector("#tiphead").focus();
  }

  function close() {
    if (!box) return;
    others(true);
    box.remove(); box = null;
    if (opener && opener.focus) { try { opener.focus(); } catch (e) {} }
  }

  document.addEventListener("click", function (e) {
    var t = e.target && e.target.closest ? e.target.closest("[data-tip-open],[data-tip-buy],[data-tip-close],[data-tip-retry]") : null;
    if (!t) return;
    if (t.hasAttribute("data-tip-open")) { e.preventDefault(); open(e.target.closest("a,button") || t); }
    else if (t.hasAttribute("data-tip-buy")) buy(t.getAttribute("data-tip-buy"));
    else if (t.hasAttribute("data-tip-close")) close();
    else if (t.hasAttribute("data-tip-retry")) { state.list = null; render(); load(); }
  });
  document.addEventListener("keydown", function (e) { if (box && e.key === "Escape") { e.preventDefault(); close(); } });

  function start() {
    var s = document.createElement("style"); s.textContent = css; document.head.appendChild(s);
    if (plugin()) document.documentElement.classList.add("tips-on");
  }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", start); else start();
  window.PlaybyearTips = { open: open, close: close, on: function () { return !!plugin(); } };
})();
