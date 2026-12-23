// Loaded in <head> so the saved theme applies before the first paint.
(() => {
  // Added from a script so a slow font server never delays the page.
  const fonts = document.createElement("link");
  fonts.rel = "stylesheet";
  fonts.href = "https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600&family=Space+Grotesk:wght@600;700&display=swap";
  document.head.append(fonts);

  const root = document.documentElement;
  let theme = null;
  try { theme = localStorage.getItem("cortex-theme"); } catch { /* storage blocked */ }
  root.dataset.theme = theme || (matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light");
  document.addEventListener("click", (event) => {
    if (!event.target.closest(".theme-toggle")) return;
    root.dataset.theme = root.dataset.theme === "dark" ? "light" : "dark";
    try { localStorage.setItem("cortex-theme", root.dataset.theme); } catch { /* storage blocked */ }
  });
})();
