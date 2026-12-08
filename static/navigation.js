(() => {
  "use strict";

  const sidebar = document.getElementById("sidenav");
  const toggle = document.getElementById("navigation-toggle");
  const status = document.getElementById("navigation-status");
  const storageKey = "hitradar.navigationCollapsed";

  function storageError(error) {
    console.warn("Could not persist HitRadar navigation preferences", error);
    status.textContent = status.dataset.failed;
    status.hidden = false;
  }

  function collapse(value) {
    sidebar.classList.toggle("is-collapsed", value);
    toggle.setAttribute("aria-expanded", String(!value));
    const label = value ? toggle.dataset.expand : toggle.dataset.collapse;
    toggle.setAttribute("aria-label", label);
    toggle.title = label;
  }

  if (sidebar) {
    try {
      collapse(localStorage.getItem(storageKey) === "true");
    } catch (error) {
      storageError(error);
    }
    toggle.hidden = false;
    toggle.addEventListener("click", () => {
      const collapsed = !sidebar.classList.contains("is-collapsed");
      collapse(collapsed);
      try {
        localStorage.setItem(storageKey, String(collapsed));
        status.hidden = true;
      } catch (error) {
        storageError(error);
      }
    });
  }

  const menus = ["profile-menu", "language-menu"].map((id) => document.getElementById(id)).filter(Boolean);
  for (const menu of menus) {
    menu.addEventListener("toggle", () => {
      if (menu.open) for (const other of menus) if (other !== menu) other.open = false;
    });
  }
  document.addEventListener("click", (event) => {
    for (const menu of menus) if (!menu.contains(event.target)) menu.open = false;
  });
  document.addEventListener("keydown", (event) => {
    if (event.key !== "Escape") return;
    for (const menu of menus) {
      if (menu.open) {
        menu.open = false;
        menu.querySelector("summary").focus();
      }
    }
  });

  // "Back" returns to the page the visitor came from (the comparison, a chart, an artist) instead of always
  // jumping to the track list. Without an earlier page of this site the link keeps going to the track list.
  const back = document.querySelector(".artist-back[data-previous]");
  if (back) {
    let origin = "";
    try {
      origin = document.referrer ? new URL(document.referrer).origin : "";
    } catch {
      origin = "";
    }
    let list = "";
    try {
      list = sessionStorage.getItem("hitradar.list") || "";
    } catch {
      list = "";
    }
    // Without a usable earlier page, the link goes to the list as the visitor last left it.
    if (list.startsWith("/?") || list === "/") back.href = list;
    if (origin === window.location.origin && window.history.length > 1) {
      back.querySelector("span").textContent = back.dataset.previous;
      back.addEventListener("click", (event) => {
        if (event.button || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
        event.preventDefault();
        window.history.back();
      });
    }
  }

  const numbers = new Intl.NumberFormat(document.documentElement.lang);
  for (const count of document.querySelectorAll("[data-stat-count]")) {
    count.textContent = numbers.format(Number(count.dataset.statCount));
  }
})();
