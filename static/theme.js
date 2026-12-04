(() => {
  const param = new URLSearchParams(location.search).get("scoutTheme");
  const theme = param || (matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light");
  document.documentElement.setAttribute("data-theme", theme);
})();
