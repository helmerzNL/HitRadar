"use strict";

(() => {
  const el = (id) => document.getElementById(id);
  const copy = el("chart-catalog-copy").dataset;
  const regions = new Intl.DisplayNames([copy.locale], { type: "region" });
  const countryName = (code) => code ? regions.of(code) : copy.chartCountryNone;
  const edit = el("chart-edit-form");
  const dialog = el("chart-delete");
  const countryFilter = el("chart-country-filter");
  let catalog = [];
  let deleting = null;
  let busy = false;

  async function json(url, options) {
    const response = await fetch(url, { cache: "no-store", ...options });
    if (!response.ok) {
      let code;
      if (response.headers.get("Content-Type")?.includes("application/json")) {
        code = (await response.json()).error;
      }
      const key = code?.replace(/_([a-z])/g, (_, letter) => letter.toUpperCase());
      throw new Error(copy[key] || (response.status === 413 ? copy.chartLogoSize : copy.failure));
    }
    return response.json();
  }

  function period(row) {
    if (row.first_year === null) return copy.chartCountryNone;
    const label = (year, week) => week ? `${year} / ${copy.week} ${week}` : String(year);
    const first = label(row.first_year, row.first_week);
    const last = label(row.last_year, row.last_week);
    return first === last ? first : `${first} \u2013 ${last}`;
  }

  function openDelete(row) {
    deleting = row;
    el("chart-delete-warning").textContent = copy.chartDeleteWarning
      .replace("{name}", row.name).replace("{n}", row.editions.toLocaleString(copy.locale));
    el("chart-delete-form").reset();
    el("chart-delete-form").hidden = true;
    el("chart-delete-next").hidden = false;
    el("chart-delete-final").disabled = true;
    el("chart-delete-status").textContent = "";
    dialog.showModal();
    el("chart-delete-close").focus();
  }

  function card(row) {
    const article = document.createElement("article");
    article.className = "chart-card";
    const heading = document.createElement("div");
    heading.className = "chart-card-heading";
    const logo = document.createElement(row.logo ? "img" : "span");
    logo.className = "chart-logo";
    if (row.logo) {
      logo.src = `/api/charts/catalog/${row.id}/logo`;
      logo.alt = "";
      logo.loading = "lazy";
    } else {
      logo.textContent = row.name.slice(0, 1).toLocaleUpperCase(copy.locale);
      logo.setAttribute("aria-hidden", "true");
    }
    const title = document.createElement("h2");
    const link = document.createElement("a");
    link.className = "artist-link chart-tile-link";
    link.href = `/?chart=${row.id}&lang=${copy.locale}`;
    link.textContent = row.name;
    title.append(link);
    heading.append(logo, title);
    article.append(heading);
    if (row.description) {
      const description = document.createElement("p");
      description.className = "chart-description";
      description.textContent = row.description;
      article.append(description);
    }
    const details = document.createElement("dl");
    for (const [label, value] of [
      [copy.statEditions, row.editions.toLocaleString(copy.locale)],
      [copy.chartPeriod, period(row)], [copy.artistCountry, countryName(row.country)],
    ]) {
      const term = document.createElement("dt");
      const definition = document.createElement("dd");
      term.textContent = label;
      definition.textContent = value;
      details.append(term, definition);
    }
    article.append(details);
    const editionsLink = document.createElement("a");
    editionsLink.className = "artist-link chart-editions-link";
    editionsLink.href = `/charts/${row.id}?lang=${copy.locale}`;
    editionsLink.textContent = copy.chartViewEditions;
    article.append(editionsLink);
    if (copy.owner === "true") {
      const actions = document.createElement("div");
      actions.className = "chart-actions";
      actions.setAttribute("role", "group");
      actions.setAttribute("aria-label", `${copy.chartActions}: ${row.name}`);
      const editLink = document.createElement("a");
      editLink.className = "chart-icon-button";
      editLink.href = `/charts/${row.id}/edit?lang=${copy.locale}`;
      editLink.setAttribute("aria-label", `${copy.chartEdit}: ${row.name}`);
      editLink.title = copy.chartEdit;
      editLink.append(el("chart-action-icons").content.querySelector("[data-edit]").cloneNode(true));
      const remove = document.createElement("button");
      remove.type = "button";
      remove.className = "secondary chart-icon-button";
      remove.setAttribute("aria-label", `${copy.chartDeleteTitle}: ${row.name}`);
      remove.title = copy.chartDeleteTitle;
      remove.append(el("chart-action-icons").content.querySelector("[data-delete]").cloneNode(true));
      remove.addEventListener("click", () => openDelete(row));
      actions.append(editLink, remove);
      article.append(actions);
    }
    return article;
  }

  function renderCatalog(message = "") {
    const selected = countryFilter.value;
    const rows = catalog.filter((row) => !selected || row.country === selected);
    el("chart-catalog-list").replaceChildren(...rows.map(card));
    el("chart-catalog-status").textContent = message || (
      !catalog.length ? copy.statEmpty : rows.length ? "" : copy.chartNoCountryResults
    );
  }

  async function loadCatalog(message = "") {
    try {
      catalog = await json("/api/charts/catalog");
      const countries = [...new Set(catalog.map((row) => row.country).filter(Boolean))]
        .map((code) => [code, countryName(code)])
        .sort((a, b) => a[1].localeCompare(b[1], copy.locale));
      const selected = countryFilter.value;
      countryFilter.replaceChildren(
        new Option(copy.chartAllCountries, ""),
        ...countries.map(([code, label]) => new Option(label, code)),
      );
      const showFilter = countries.length > 1;
      el("chart-country-filter-label").hidden = !showFilter;
      if (showFilter && countries.some(([code]) => code === selected)) countryFilter.value = selected;
      renderCatalog(message);
    } catch (error) {
      el("chart-catalog-status").textContent = error.message;
    }
  }

  if (edit) {
    const country = el("chart-country");
    const options = copy.countries.split(" ").map((code) => [code, countryName(code)])
      .sort((a, b) => a[1].localeCompare(b[1], copy.locale));
    const selected = country.value;
    country.replaceChildren(country.options[0], ...options.map(([code, label]) => new Option(label, code)));
    country.value = selected;
    const upload = el("chart-logo");
    upload.addEventListener("change", () => {
      const remove = edit.elements.remove_logo;
      if (upload.files.length && remove) remove.checked = false;
    });
    edit.elements.remove_logo?.addEventListener("change", (event) => {
      if (event.target.checked) upload.value = "";
    });
    edit.addEventListener("submit", async (event) => {
      event.preventDefault();
      if (busy) return;
      const status = el("chart-edit-status");
      status.textContent = "";
      if (upload.files[0]?.size > 512 * 1024) {
        status.textContent = copy.chartLogoSize;
        return;
      }
      const data = new FormData(edit);
      busy = true;
      for (const control of edit.querySelectorAll("input, select, textarea, button")) control.disabled = true;
      try {
        await json(`/api/charts/catalog/${edit.dataset.id}`, { method: "POST", body: data });
        location.assign(`/charts?lang=${copy.locale}&saved=1`);
      } catch (error) {
        status.textContent = error.message;
      } finally {
        busy = false;
        for (const control of edit.querySelectorAll("input, select, textarea, button")) control.disabled = false;
      }
    });
  } else if (countryFilter) {
    countryFilter.addEventListener("change", () => renderCatalog());
    loadCatalog(new URLSearchParams(location.search).get("saved") === "1" ? copy.saved : "");
  } else {
    for (const label of document.querySelectorAll("[data-chart-country]")) {
      label.textContent = countryName(label.dataset.chartCountry);
    }
  }

  if (dialog) {
    el("chart-delete-next").addEventListener("click", () => {
      el("chart-delete-next").hidden = true;
      el("chart-delete-form").hidden = false;
      el("chart-delete-name").focus();
    });
    el("chart-delete-name").addEventListener("input", (event) => {
      el("chart-delete-final").disabled = event.target.value !== deleting?.name || busy;
    });
    el("chart-delete-close").addEventListener("click", () => { if (!busy) dialog.close(); });
    dialog.addEventListener("cancel", (event) => { if (busy) event.preventDefault(); });
    el("chart-delete-form").addEventListener("submit", async (event) => {
      event.preventDefault();
      if (busy || !deleting || el("chart-delete-name").value !== deleting.name) return;
      busy = true;
      el("chart-delete-final").disabled = true;
      el("chart-delete-close").disabled = true;
      el("chart-delete-name").disabled = true;
      el("chart-delete-status").textContent = "";
      try {
        await json(`/api/charts/catalog/${deleting.id}/delete`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ confirmed: true, name: deleting.name, editions: deleting.editions }),
        });
        dialog.close();
        await loadCatalog(copy.chartDeleted);
      } catch (error) {
        el("chart-delete-status").textContent = error.message;
      } finally {
        busy = false;
        el("chart-delete-final").disabled = false;
        el("chart-delete-close").disabled = false;
        el("chart-delete-name").disabled = false;
      }
    });
  }
})();
