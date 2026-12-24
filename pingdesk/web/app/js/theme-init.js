// Pre-paint theme initializer (light paper default; dark optional).
(() => {
  try {
    const saved = localStorage.getItem("pingdesk.theme");
    if (saved === "dark") {
      document.documentElement.dataset.theme = "dark";
      const meta = document.querySelector('meta[name="theme-color"]');
      if (meta) meta.setAttribute("content", "#171614");
    }
  } catch {}
})();
