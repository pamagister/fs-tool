// fs-tool web UI (placeholder). Replaced by the full app in Phase 4.
(async () => {
  const status = document.getElementById("status");
  try {
    const response = await fetch("/api/config");
    const config = await response.json();
    status.textContent = config.config_path
      ? `Config: ${config.config_path}`
      : "Ready";
  } catch (error) {
    status.textContent = `Error: ${error}`;
  }
})();