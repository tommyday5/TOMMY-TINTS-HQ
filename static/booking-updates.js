(() => {
  "use strict";
  const banner = document.getElementById("booking-update");
  const button = document.getElementById("booking-update-now");
  const wizard = document.getElementById("wizard");
  const versionPattern = /^(?:[a-f0-9]{40}|local-[a-f0-9]{12})$/;
  if (!banner || !button || !wizard || !versionPattern.test(banner.dataset.build)) return;
  const loaded = banner.dataset.build;
  let latest = loaded;
  let checking = false;
  const safeToReload = () =>
    typeof window.bookingsMayReloadForUpdate === "function" &&
    window.bookingsMayReloadForUpdate();
  function render() {
    banner.hidden = latest === loaded || !safeToReload();
  }
  const observer = new MutationObserver(render);
  observer.observe(wizard, { attributes: true, attributeFilter: ["class"] });
  for (const id of ["requestResult", "submitRequest"]) {
    const el = document.getElementById(id);
    if (el) observer.observe(el, { attributes: true, childList: true, subtree: true });
  }
  wizard.addEventListener("input", () => queueMicrotask(render), true);
  wizard.addEventListener("click", () => queueMicrotask(render), true);
  button.addEventListener("click", () => {
    if (safeToReload() && latest !== loaded) window.location.reload();
  });
  async function check() {
    if (checking || document.visibilityState === "hidden") return;
    checking = true;
    try {
      const response = await fetch("/api/public/bookings-version", { cache: "no-store", credentials: "omit", redirect: "error" });
      if (!response.ok) return;
      const {version} = await response.json();
      if (typeof version !== "string" || !versionPattern.test(version)) return;
      latest = version;
      render();
    } catch { /* a network error is not a release */ }
    finally { checking = false; }
  }
  for (const event of ["pageshow", "focus", "online"]) window.addEventListener(event, check);
  document.addEventListener("visibilitychange", check);
  window.setInterval(check, 60000);
  check();
})();
