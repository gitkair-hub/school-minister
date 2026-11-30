/* Apply before CSS. The browser follows its system scheme unless the user chooses one. */
(() => {
  const root = document.documentElement;
  const settings = {
    theme: { key: "school-theme", fallback: "system", values: ["system", "light", "dark"] },
    palette: {
      key: "school-palette",
      fallback: "indigo",
      values: ["indigo", "teal", "sage", "amber", "rose", "graphite"],
    },
  };

  for (const [name, config] of Object.entries(settings)) {
    let saved;
    try { saved = localStorage.getItem(config.key); } catch { /* Storage can be unavailable. */ }
    root.dataset[name] = config.values.includes(saved) ? saved : config.fallback;
  }

  // Show the opening screen once per tab, before the first rendering of the page.
  try {
    const introKey = "school-opening-seen";
    if (!sessionStorage.getItem(introKey)) {
      const finishOpening = () => {
        if (root.dataset.siteOpening !== "loading") return;
        clearTimeout(deadline);
        delete root.dataset.siteOpening;
        document.removeEventListener("focusin", finishOpening);
        try { sessionStorage.setItem(introKey, "1"); } catch { /* Opening still clears. */ }
      };
      // If a resource stalls or the tab is hidden, the interface can still open.
      const deadline = setTimeout(finishOpening, 2000);
      window.addEventListener("load", () => {
        if (document.hidden || matchMedia("(prefers-reduced-motion: reduce)").matches) {
          finishOpening();
        } else {
          // Let the browser paint the opening before clearing it on fast connections.
          requestAnimationFrame(() => requestAnimationFrame(finishOpening));
        }
      }, { once: true });
      document.addEventListener("focusin", finishOpening, { once: true });
      root.dataset.siteOpening = "loading";
    }
  } catch { /* Without session storage, show the page immediately. */ }

  document.addEventListener("DOMContentLoaded", () => {
    for (const [name, config] of Object.entries(settings)) {
      for (const control of document.querySelectorAll(`[name="appearance-${name}"]`)) {
        control.checked = control.value === root.dataset[name];
        control.addEventListener("change", () => {
          if (!control.checked) return;
          root.dataset[name] = control.value;
          try { localStorage.setItem(config.key, control.value); } catch { /* Apply for this page. */ }
        });
      }
    }
  });
})();
