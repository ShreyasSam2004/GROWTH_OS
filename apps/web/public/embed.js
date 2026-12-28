/* GrowthOS website chat. Loads nothing from GrowthOS until a visitor opens the chat. */
(function () {
  var script = document.currentScript || document.querySelector('script[src$="/embed.js"][data-key]');
  if (!script || window.__growthosChat) return;
  var key = script.getAttribute("data-key");
  if (!key) return;
  window.__growthosChat = true;

  var origin = new URL(script.src, location.href).origin;
  var ta = (script.getAttribute("data-language") || document.documentElement.lang || "").slice(0, 2) === "ta";
  var campaign = script.getAttribute("data-campaign") || new URLSearchParams(location.search).get("c") || "";
  var label = ta ? "எங்களுடன் பேசுங்கள்" : "Chat with us";

  var button = document.createElement("button");
  button.type = "button";
  button.textContent = label;
  button.setAttribute("aria-expanded", "false");
  button.style.cssText = "all:initial;box-sizing:border-box;position:fixed;right:20px;bottom:20px;z-index:2147483000;padding:12px 20px;border-radius:12px;background:#14573f;color:#fff;font:600 15px/1.2 system-ui,sans-serif;cursor:pointer;box-shadow:0 6px 24px rgba(10,40,28,.28)";
  button.onfocus = function () { button.style.outline = "3px solid #9fd0bb"; button.style.outlineOffset = "2px"; };
  button.onblur = function () { button.style.outline = "none"; };

  var frame = null;
  var small = window.matchMedia("(max-width: 520px)");
  function place() {
    if (!frame) return;
    frame.style.cssText = "border:0;position:fixed;z-index:2147483001;background:#fff;color-scheme:light;" +
      (small.matches ? "inset:0;width:100%;height:100%;" : "right:20px;bottom:20px;width:380px;height:min(620px,calc(100dvh - 40px));border-radius:14px;box-shadow:0 12px 48px rgba(10,40,28,.28);");
  }
  function open() {
    if (!frame) {
      frame = document.createElement("iframe");
      frame.title = label;
      frame.src = origin + "/widget?key=" + encodeURIComponent(key) + "&lang=" + (ta ? "ta" : "en") + "&c=" + encodeURIComponent(campaign);
      document.body.appendChild(frame);
    }
    frame.hidden = false;
    place();
    button.style.display = "none";
    button.setAttribute("aria-expanded", "true");
    frame.focus();
  }
  function close() {
    if (frame) frame.style.display = "none";
    button.style.display = "";
    button.setAttribute("aria-expanded", "false");
    button.focus();
  }
  button.onclick = open;
  small.addEventListener("change", function () { if (frame && frame.style.display !== "none") place(); });
  window.addEventListener("message", function (e) {
    if (frame && e.origin === origin && e.source === frame.contentWindow && e.data === "growthos:close") close();
  });
  document.body.appendChild(button);
})();
