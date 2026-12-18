(() => {
    "use strict";
    const home = document.getElementById("overview");
    const tray = document.getElementById("hq-home-refresh");
    const bubble = document.getElementById("hq-home-refresh-bubble");
    const status = document.getElementById("hq-home-refresh-status");
    const button = document.getElementById("hq-home-refresh-button");
    if (!home || !tray || !bubble || !status || !button) return;
    const install = window.matchMedia("(display-mode: standalone)").matches || navigator.standalone === true;
    const motion = window.matchMedia("(prefers-reduced-motion: reduce)");
    const threshold = 86;
    const controls = "input,textarea,select,[contenteditable]:not([contenteditable=false]),[role=textbox]";
    let pull = null, dirty = false, busy = false, audio;
    const homeVisible = () => !home.hidden && !home.classList.contains("hidden");
    const top = () => Math.abs(window.scrollY) < 2 || (window.scrollY < 0 && install);
    function editing() {
        return dirty || !!document.activeElement?.matches?.(controls) ||
            !!document.querySelector('dialog[open], .hq-mobile-more[open], [aria-modal="true"]:not([hidden])');
    }
    for (const event of ["input", "change", "submit"]) {
        document.addEventListener(event, e => {
            // This specific control filters the already loaded, read-only sheet
            // records. Everything else stays protected across same-shell panes.
            if (event !== "submit" &&
                e.target?.matches?.('#sheetJobsBrowser #sheetJobsSearch[type="search"]')) return;
            if (e.target?.closest?.("main")) dirty = true;
        }, true);
    }
    function draw(distance = 0, state = "idle") {
        bubble.dataset.state = state;
        bubble.style.setProperty("--pull-offset", Math.min(58, Math.round(distance * .54)) + "px");
    }
    function reset() {
        pull = null;
        if (!busy) draw();
    }
    function feedback() {
        try {
            if (navigator.vibrate?.(12)) return;
            if (motion.matches) return;
            const Audio = window.AudioContext || window.webkitAudioContext;
            if (!Audio) return;
            audio ||= new Audio();
            const play = () => {
                const t = audio.currentTime;
                const pop = audio.createOscillator(), volume = audio.createGain();
                pop.type = "sine";
                pop.frequency.setValueAtTime(635, t);
                pop.frequency.exponentialRampToValueAtTime(265, t + .052);
                volume.gain.setValueAtTime(.045, t);
                volume.gain.exponentialRampToValueAtTime(.001, t + .06);
                pop.connect(volume); volume.connect(audio.destination);
                pop.start(t); pop.stop(t + .07);
                pop.onended = () => { pop.disconnect(); volume.disconnect(); };
            };
            if (audio.state === "running") play();
            else audio.resume().then(play).catch(() => {});
        } catch (_) { /* Visual feedback works with muted or restricted audio. */ }
    }
    async function refresh(isPull) {
        if (busy || !homeVisible()) return;
        if (editing()) {
            status.textContent = "Finish editing, or reopen Home, before refreshing.";
            return;
        }
        busy = true;
        button.disabled = true;
        status.textContent = "Refreshing HQ…";
        draw(threshold, "refreshing");
        if (isPull) feedback();
        let navigating = false;
        const controller = new AbortController();
        const deadline = window.setTimeout(() => controller.abort(), 7000);
        try {
            const response = await fetch("/api/hq/version", {
                cache: "no-store", credentials: "omit", redirect: "error", signal: controller.signal
            });
            const version = (await response.json()).version;
            if (!response.ok || response.redirected || typeof version !== "string" ||
                !/^[a-zA-Z0-9._-]{1,128}$/.test(version)) throw Error("refresh");
            if (!homeVisible() || editing()) {
                status.textContent = "Refresh cancelled to keep your changes.";
                return;
            }
            navigating = true;
            window.location.reload();
        } catch (_) {
            navigating = false;
            status.textContent = "Couldn’t refresh. Check your connection and try again.";
        } finally {
            window.clearTimeout(deadline);
            if (!navigating) {
                busy = false; button.disabled = false; draw();
            }
        }
    }
    button.addEventListener("click", () => refresh(false));
    tray.hidden = false;
    if (!install) return;
    document.documentElement.classList.add("hq-installed-refresh");
    function blockedTarget(target) {
        if (!target?.closest || target.closest(controls + ",a,button,summary,[role=button],[data-no-pull]")) return true;
        for (let node = target; node && node !== document.body && node !== document.documentElement; node = node.parentElement) {
            if (node.scrollHeight > node.clientHeight + 2 && /auto|scroll/.test(window.getComputedStyle(node).overflowY)) return true;
        }
        return false;
    }
    window.addEventListener("touchstart", e => {
        reset();
        if (busy || !homeVisible() || !top() || editing() || e.touches.length !== 1 || blockedTarget(e.target)) return;
        const t = e.touches[0];
        if (t.clientX < 22 || t.clientX > window.innerWidth - 22) return;
        pull = {id:t.identifier,x:t.clientX,y:t.clientY,ready:false};
    }, {passive:true});
    window.addEventListener("touchmove", e => {
        if (!pull) return;
        if (e.touches.length !== 1 || !top() || !homeVisible() || editing()) { reset(); return; }
        const t = e.touches[0], dx = Math.abs(t.clientX - pull.x), dy = t.clientY - pull.y;
        if (t.identifier !== pull.id || dy < -8 || dx > Math.max(18, dy * .72)) { reset(); return; }
        if (dy < 7) { pull.ready = false; draw(); return; }
        if (e.cancelable) e.preventDefault();
        pull.ready = dy >= threshold;
        draw(dy, pull.ready ? "ready" : "pulling");
    }, {passive:false});
    window.addEventListener("touchend", e => {
        if (!pull) return;
        const fire = pull.ready && e.touches.length === 0 &&
            Array.from(e.changedTouches).some(t => t.identifier === pull.id) && top();
        reset();
        if (fire) return refresh(true);
    });
    window.addEventListener("touchcancel", reset, {passive:true});
    window.addEventListener("pagehide", reset);
    window.addEventListener("popstate", reset);
    window.addEventListener("pageshow", e => {
        if (e.persisted && busy) { busy = false; button.disabled = false; status.textContent = ""; reset(); }
    });
})();
