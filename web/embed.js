/**
 * FDE Desk Pro v3.0 — 1-Line Commercial Website Floating Widget Script
 * Usage: <script src="https://desk.your-domain.com/embed.js" data-server="https://desk.your-domain.com" async></script>
 */
(function () {
  if (window.__FDE_DESK_WIDGET_V3__) return;
  window.__FDE_DESK_WIDGET_V3__ = true;

  var script = document.currentScript || {};
  var server = (script.getAttribute && script.getAttribute("data-server")) || window.location.origin;

  var launcher = document.createElement("button");
  launcher.setAttribute("aria-label", "打开在线客服");
  launcher.style.cssText = [
    "position:fixed", "right:24px", "bottom:24px", "z-index:2147483000",
    "width:58px", "height:58px", "border-radius:999px", "border:none",
    "background:#18181b", "color:#fff", "cursor:pointer",
    "box-shadow:0 12px 32px rgba(17,17,19,0.32)",
    "display:flex", "align-items:center", "justify-content:center",
    "font-family:-apple-system,PingFang SC,sans-serif", "font-weight:700", "font-size:14px"
  ].join(";");
  launcher.innerHTML = "AI";

  var frameWrap = document.createElement("div");
  frameWrap.style.cssText = [
    "position:fixed", "right:24px", "bottom:94px", "z-index:2147483000",
    "width:406px", "max-width:calc(100vw - 32px)", "height:630px", "max-height:calc(100vh - 120px)",
    "border-radius:18px", "overflow:hidden", "display:none",
    "box-shadow:0 24px 64px rgba(17,17,19,0.28)", "border:1px solid rgba(17,17,19,0.12)", "background:#fff"
  ].join(";");

  var iframe = document.createElement("iframe");
  iframe.src = server.replace(/\/$/, "") + "/chat?embed=1";
  iframe.style.cssText = "width:100%;height:100%;border:none;";
  frameWrap.appendChild(iframe);

  var open = false;
  launcher.addEventListener("click", function () {
    open = !open;
    frameWrap.style.display = open ? "block" : "none";
    launcher.innerHTML = open ? "×" : "AI";
  });

  document.body.appendChild(frameWrap);
  document.body.appendChild(launcher);
})();
