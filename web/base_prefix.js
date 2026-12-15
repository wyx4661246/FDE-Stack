// Universal subpath support: seamlessly works both at root "/" and behind Nginx "/desk/"
(function () {
  var base = location.pathname.indexOf("/desk") === 0 ? "/desk" : "";
  window.__AETHER_BASE__ = base;
  if (!base) return;

  var origFetch = window.fetch.bind(window);
  window.fetch = function (input, init) {
    if (typeof input === "string" && (input.indexOf("/api/") === 0 || input.indexOf("/uploads/") === 0 || input.indexOf("/static/") === 0)) {
      input = base + input;
    }
    return origFetch(input, init);
  };

  var OrigWS = window.WebSocket;
  window.WebSocket = function (url, protocols) {
    if (typeof url === "string") {
      url = url.replace(/^(wss?:\/\/[^/]+)(\/ws\/)/, "$1" + base + "$2");
    }
    return protocols !== undefined ? new OrigWS(url, protocols) : new OrigWS(url);
  };
  window.WebSocket.prototype = OrigWS.prototype;
  window.WebSocket.CONNECTING = OrigWS.CONNECTING;
  window.WebSocket.OPEN = OrigWS.OPEN;
  window.WebSocket.CLOSING = OrigWS.CLOSING;
  window.WebSocket.CLOSED = OrigWS.CLOSED;
})();
