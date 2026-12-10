(() => {
    "use strict";
    const board = document.getElementById("today-board-content");
    const controls = document.getElementById("today-refresh");
    const button = document.getElementById("today-refresh-button");
    const status = document.getElementById("today-refresh-status");
    const handle = document.getElementById("today-pull");
    const label = document.getElementById("today-pull-label");
    const fill = document.getElementById("today-pull-fill");
    if (!board || !controls || !button || !status || !handle || !label || !fill) return;
    let busy = false, start = null, ready = false;
    let last = board.innerHTML;
    const threshold = 88;
    // The task-row date fields are the only editable inputs in this fragment.
    // Compare live values with their rendered defaults, not a permanent dirty latch:
    // restoring the original date permits refresh, but blur alone never discards edits.
    // Quick add (including its own date and focus) is outside this fragment.
    function editing() {
        return board.contains(document.activeElement) ||
            Array.from(board.querySelectorAll('input[type="date"]')).some(input => input.value !== input.defaultValue);
    }
    async function refresh() {
        if (busy) return;
        if (editing()) { status.textContent = "Finish editing the task before refreshing."; return; }
        busy = true;
        button.disabled = true;
        status.textContent = "Refreshing…";
        try {
            const response = await fetch("/hq/today", {
                method: "GET", credentials: "same-origin", cache: "no-store", redirect: "error"
            });
            if (response.status !== 200 || response.redirected ||
                !/^text\/html\b/i.test(response.headers.get("Content-Type") || "") ||
                !/\bno-store\b/i.test(response.headers.get("Cache-Control") || "")) throw Error("read");
            const html = await response.text();
            const parsed = new DOMParser().parseFromString(html, "text/html");
            const fresh = parsed.getElementById("today-board-content");
            const token = doc => doc.querySelector('form.quick input[name="csrf"]')?.value;
            if (!fresh || fresh.dataset.boardVersion !== "1" ||
                fresh.children.length !== 4 ||
                fresh.children[0].tagName !== "P" ||
                fresh.children[1].tagName !== "SECTION" ||
                fresh.children[2].tagName !== "SECTION" ||
                !fresh.lastElementChild.hasAttribute("data-board-end") ||
                !token(document) || token(document) !== token(parsed)) throw Error("incomplete");
            if (editing()) { status.textContent = "Finish editing the task before refreshing."; return; }
            if (fresh.innerHTML === last) {
                status.textContent = "Checked · no changes";
                return;
            }
            const groups = new Set(Array.from(board.querySelectorAll("details[data-group][open]"), item => item.dataset.group));
            last = fresh.innerHTML;
            board.replaceChildren(...Array.from(fresh.childNodes));
            for (const item of board.querySelectorAll("details[data-group]")) item.open = groups.has(item.dataset.group);
            status.textContent = "✓ Updated";
        } catch (_) {
            status.textContent = "Couldn't refresh · check connection or unlock HQ.";
        } finally {
            busy = false;
            button.disabled = false;
        }
    }
    function reset() {
        start = null; ready = false;
        handle.dataset.ready = "false";
        label.textContent = "Pull down here to refresh";
        fill.style.width = "0%";
    }
    button.addEventListener("click", refresh);
    controls.hidden = false;
    // A dedicated pull surface only in the installed app avoids competing with
    // Safari's native pull gesture and leaves page/input/nested scrolling alone.
    const standalone = window.matchMedia("(display-mode: standalone)").matches || navigator.standalone === true;
    if (!standalone) return;
    handle.hidden = false;
    handle.addEventListener("touchstart", event => {
        reset();
        if (busy || event.touches.length !== 1 || window.scrollY > 0) return;
        start = event.touches[0].clientY;
    }, {passive:true});
    handle.addEventListener("touchmove", event => {
        if (start === null) return;
        if (event.touches.length !== 1) { reset(); return; }
        const distance = Math.max(0, event.touches[0].clientY - start);
        ready = distance >= threshold;
        handle.dataset.ready = String(ready);
        label.textContent = ready ? "Release to refresh" : "Pull down here to refresh";
        // Eased resistance; no bouncing or movement of the actual board.
        const progress = Math.min(100, 100 * Math.sqrt(distance / threshold));
        fill.style.width = progress + "%";
    }, {passive:true});
    handle.addEventListener("touchend", event => {
        const fire = ready && start !== null && event.touches.length === 0;
        reset();
        if (fire) return refresh();
    });
    handle.addEventListener("touchcancel", reset);
})();
