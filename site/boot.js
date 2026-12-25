// Before the first paint: with JavaScript the buttons work, with WebGL and motion the desk is real.
(function (d) {
  d.classList.add("js");
  d.layoutFor = function (w, h) { return h < 520 && w > h ? "low" : w / h < 0.98 || w < 700 ? "tall" : "wide"; };
  try { if (!matchMedia("(prefers-reduced-motion: reduce)").matches && document.createElement("canvas").getContext("webgl2")) {
    d.classList.add("live");
    d.dataset.layout = d.layoutFor(d.clientWidth, innerHeight);          // known before the first paint, so nothing jumps
  } } catch (e) {}
})(document.documentElement);
