// Background Heartbeat Web Worker
// Keeps spot & strategy polling active at full speed even when Chrome is minimized or tab is hidden.
let spotTimer = null;
let pollTimer = null;

self.onmessage = function (e) {
    const cmd = e.data && e.data.cmd;
    if (cmd === "start") {
        const spotMs = (e.data && e.data.spotMs) || 250;
        const pollMs = (e.data && e.data.pollMs) || 250;
        if (spotTimer) clearInterval(spotTimer);
        if (pollTimer) clearInterval(pollTimer);
        spotTimer = setInterval(() => self.postMessage({ type: "spot" }), spotMs);
        pollTimer = setInterval(() => self.postMessage({ type: "poll" }), pollMs);
    } else if (cmd === "stop") {
        if (spotTimer) clearInterval(spotTimer);
        if (pollTimer) clearInterval(pollTimer);
        spotTimer = null;
        pollTimer = null;
    }
};
