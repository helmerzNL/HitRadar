(() => {
  "use strict";

  const key = "hitradar-appearance";
  const defaults = { mode: "system", accent: "rose", contrast: false, reduceMotion: false };
  const dark = matchMedia("(prefers-color-scheme: dark)");
  const contrast = matchMedia("(prefers-contrast: more)");
  const motion = matchMedia("(prefers-reduced-motion: reduce)");
  const root = document.documentElement;
  const param = new URLSearchParams(location.search).get("scoutTheme");
  let preview = ["light", "dark"].includes(param) ? param : null;
  let storageFailed = false;

  function parse(value) {
    if (value === null) return { ...defaults };
    const data = JSON.parse(value);
    if (!data || !["system", "light", "dark"].includes(data.mode)
      || !["rose", "blue", "amber"].includes(data.accent)
      || typeof data.contrast !== "boolean" || typeof data.reduceMotion !== "boolean") {
      throw new Error("Invalid appearance preferences");
    }
    return { mode: data.mode, accent: data.accent, contrast: data.contrast, reduceMotion: data.reduceMotion };
  }

  let preferences;
  try {
    preferences = parse(localStorage.getItem(key));
  } catch (error) {
    console.warn("Could not read HitRadar appearance preferences", error);
    storageFailed = true;
    preferences = { ...defaults };
  }

  function apply() {
    root.dataset.theme = preview || (preferences.mode === "system" ? (dark.matches ? "dark" : "light") : preferences.mode);
    root.dataset.accent = preferences.accent;
    root.dataset.contrast = preferences.contrast || contrast.matches ? "more" : "auto";
    root.dataset.motion = preferences.reduceMotion || motion.matches ? "reduce" : "auto";
  }

  apply();
  for (const media of [dark, contrast, motion]) media.addEventListener("change", apply);

  function syncForm() {
    const form = document.getElementById("appearance-form");
    if (!form) return;
    form.elements.mode.value = preferences.mode;
    form.elements.accent.value = preferences.accent;
    form.elements.contrast.checked = preferences.contrast;
    form.elements.reduceMotion.checked = preferences.reduceMotion;
  }

  function status(saved) {
    const target = document.getElementById("appearance-status");
    if (target) target.textContent = saved ? target.dataset.saved : target.dataset.failed;
  }

  function save() {
    preview = null;
    apply();
    try {
      localStorage.setItem(key, JSON.stringify(preferences));
      storageFailed = false;
      status(true);
    } catch (error) {
      console.warn("Could not save HitRadar appearance preferences", error);
      storageFailed = true;
      status(false);
    }
  }

  document.addEventListener("DOMContentLoaded", () => {
    const form = document.getElementById("appearance-form");
    if (!form) return;
    syncForm();
    if (storageFailed) status(false);
    form.addEventListener("submit", (event) => event.preventDefault());
    form.addEventListener("change", () => {
      preferences = {
        mode: form.elements.mode.value,
        accent: form.elements.accent.value,
        contrast: form.elements.contrast.checked,
        reduceMotion: form.elements.reduceMotion.checked,
      };
      save();
    });
    document.getElementById("appearance-reset").addEventListener("click", () => {
      preferences = { ...defaults };
      syncForm();
      save();
    });
  });

  window.addEventListener("storage", (event) => {
    if (event.key !== key && event.key !== null) return;
    try {
      preferences = parse(event.newValue);
      storageFailed = false;
      apply();
      syncForm();
    } catch (error) {
      console.warn("Could not synchronize HitRadar appearance preferences", error);
      storageFailed = true;
      status(false);
    }
  });
})();
