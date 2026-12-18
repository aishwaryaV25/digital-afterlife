// Runs before the first paint so a chosen theme never flashes the other one.
try {
  const theme = localStorage.getItem("afterlife.theme");
  if (theme === "light" || theme === "dark") document.documentElement.dataset.theme = theme;
} catch {
  // Storage is blocked. Follow the system setting.
}
