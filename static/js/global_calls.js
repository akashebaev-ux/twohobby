/* jshint esversion: 11 */
/* global currentUser, gettext, interpolate */

/**
 * Incoming call popup, shown on every page.
 */
(function () {
    "use strict";

    const globalCallPanel = document.getElementById("global-call-panel");

    if (!globalCallPanel) {
        return;
    }

    const callProtocol =
        window.location.protocol === "https:" ? "wss://" : "ws://";

    const globalCallSocket = new WebSocket(
        callProtocol + window.location.host + "/ws/calls/"
    );

    // The call currently ringing in the popup.
    let ringingCallId = null;

    function hidePopup() {
        ringingCallId = null;
        globalCallPanel.classList.add("hidden");
    }

    window.addEventListener("beforeunload", function () {
        globalCallSocket.close();
    });

    document.getElementById("global-accept-call").onclick = function () {
        const callId = ringingCallId;
        const roomId = globalCallPanel.dataset.roomId;

        if (!callId) {
            return;
        }

        hidePopup();

        // Already in that chat: answer right here.
        if (
            window.TwoHobbyCalls
            && window.TwoHobbyCalls.roomId === String(roomId)
        ) {
            window.TwoHobbyCalls.accept(callId);
            return;
        }

        sessionStorage.setItem("acceptIncomingCall", String(callId));
        window.location.href = `/chat/${roomId}/`;
    };

    document.getElementById("global-decline-call").onclick = function () {
        if (
            ringingCallId
            && globalCallSocket.readyState === WebSocket.OPEN
        ) {
            globalCallSocket.send(JSON.stringify({
                type: "call_decline",
                call_id: ringingCallId,
            }));
        }

        hidePopup();
    };

    globalCallSocket.onmessage = function (e) {
        const data = JSON.parse(e.data);

        if (
            data.type === "incoming_call"
            && data.username !== currentUser
        ) {
            ringingCallId = data.call_id;
            globalCallPanel.dataset.roomId = data.room_id;
            document.getElementById("global-call-status").textContent =
                interpolate(
                    gettext("%(name)s is calling you…"),
                    { name: data.username },
                    true
                );
            globalCallPanel.classList.remove("hidden");
            return;
        }

        // Stopped ringing: cancelled, declined, or answered elsewhere.
        if (
            data.type === "call_cancelled"
            && data.call_id === ringingCallId
        ) {
            hidePopup();
        }
    };
}());
