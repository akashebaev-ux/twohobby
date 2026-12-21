/* jshint esversion: 11 */
/* global RTCPeerConnection, RTCSessionDescription, RTCIceCandidate,
roomId, currentUser, gettext, interpolate */

/**
 * Voice calls in a chat room (WebRTC, audio only).
 *
 * The server keeps track of each call (ringing, answered, ended)
 * and of each person's 5 minutes of calls per day; this script
 * runs one call at a time per page and talks to the other phone
 * directly once connected.
 */
(function () {
    "use strict";

    const configElement = document.getElementById("call-config");
    const config = configElement
        ? JSON.parse(configElement.textContent)
        : {};
    const iceServers = config.ice_servers || [
        { urls: "stun:stun.l.google.com:19302" },
    ];

    const openCallBtn = document.getElementById("open-call-ui");
    const callPanel = document.getElementById("call-panel");
    const hangUpBtn = document.getElementById("decline-call");
    const acceptBtn = document.getElementById("accept-call");
    const statusText = document.getElementById("call-status");
    const timerText = document.getElementById("call-timer");
    const remoteAudio = document.getElementById("remote-audio");
    const unmuteBtn = document.getElementById("call-unmute");

    if (!callPanel || !openCallBtn) {
        return;
    }

    // The one call this page is part of: {id, role, state}.
    let call = null;
    let peer = null;
    let localStream = null;
    let pendingCandidates = [];
    let ringTimer = null;
    let limitTimer = null;
    let tickTimer = null;
    let hideTimer = null;

    const END_MESSAGES = {
        hangup: gettext("Call ended"),
        declined: gettext("Call declined"),
        no_answer: gettext("No answer"),
        missed: gettext("This call is no longer available"),
        time_limit: gettext("Today's call time is used up"),
        failed: gettext("Couldn't connect the call. Please try again."),
        no_microphone: gettext("The other person's microphone is off"),
    };

    function send(payload) {
        const socket = window.chatSocket;

        if (socket && socket.readyState === WebSocket.OPEN) {
            socket.send(JSON.stringify(payload));
            return true;
        }

        return false;
    }

    function setStatus(text) {
        statusText.textContent = text;
    }

    function showPanel() {
        window.clearTimeout(hideTimer);
        callPanel.classList.remove("hidden");
    }

    function hidePanelSoon() {
        window.clearTimeout(hideTimer);
        hideTimer = window.setTimeout(function () {
            if (!call) {
                callPanel.classList.add("hidden");
            }
        }, 2500);
    }

    function updateButtons() {
        acceptBtn.hidden = !(call && call.state === "incoming");
        hangUpBtn.setAttribute(
            "aria-label",
            call && call.state === "incoming"
                ? gettext("Decline")
                : gettext("Hang up")
        );
    }

    // Time left

    function formatTime(seconds) {
        const minutes = Math.floor(seconds / 60);
        return `${minutes}:${String(seconds % 60).padStart(2, "0")}`;
    }

    function startLimit(limitSeconds) {
        const endsAt = Date.now() + limitSeconds * 1000;

        function tick() {
            const left = Math.max(0, Math.round((endsAt - Date.now()) / 1000));
            timerText.textContent = interpolate(
                gettext("%(time)s left today"),
                { time: formatTime(left) },
                true
            );
        }

        stopLimit();
        tick();
        timerText.hidden = false;
        tickTimer = window.setInterval(tick, 1000);
        limitTimer = window.setTimeout(function () {
            hangUp("time_limit");
        }, limitSeconds * 1000);
    }

    function stopLimit() {
        window.clearTimeout(limitTimer);
        window.clearInterval(tickTimer);
        limitTimer = null;
        tickTimer = null;
        timerText.hidden = true;
    }

    // Microphone and connection

    async function getMicrophone() {
        if (localStream) {
            return localStream;
        }

        if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
            const error = new Error("getUserMedia unavailable");
            error.name = "Unsupported";
            throw error;
        }

        try {
            localStream = await navigator.mediaDevices.getUserMedia({
                audio: {
                    echoCancellation: true,
                    noiseSuppression: true,
                    autoGainControl: true,
                },
                video: false,
            });
        } catch (error) {
            // A refusal is final; anything else may be the audio
            // options, so try once more with the plainest request.
            if (error.name === "NotAllowedError"
                || error.name === "SecurityError") {
                throw error;
            }

            localStream = await navigator.mediaDevices.getUserMedia({
                audio: true,
            });
        }

        return localStream;
    }

    // What to tell the person when the microphone can't be used.
    function microphoneHelp(error) {
        const name = error && error.name;
        const agent = navigator.userAgent;
        const iphone = /iPhone|iPad|iPod/.test(agent);
        const browser = /CriOS/.test(agent) ? "Chrome" : "Safari";

        if (name === "Unsupported") {
            return gettext(
                "This browser can't use the microphone. Open TwoHobby "
                + "in Safari or Chrome."
            );
        }

        if (name === "NotAllowedError" || name === "SecurityError") {
            if (iphone) {
                return interpolate(
                    gettext(
                        "The microphone is blocked. On your iPhone open "
                        + "Settings → %(browser)s → turn on Microphone. "
                        + "Then reload this page and allow the "
                        + "microphone when asked."
                    ),
                    { browser },
                    true
                );
            }

            return gettext(
                "The microphone is blocked for this site. Allow it in "
                + "the browser's site settings (the icon next to the "
                + "address), then reload the page."
            );
        }

        if (name === "NotFoundError" || name === "OverconstrainedError") {
            return gettext("No microphone was found on this device.");
        }

        if (name === "NotReadableError" || name === "AbortError") {
            return gettext(
                "Another app is using the microphone (for example a "
                + "phone or WhatsApp call). Close it and try again."
            );
        }

        return gettext("Couldn't start the microphone. Please try again.");
    }

    // Keep a microphone problem on screen until the person closes it.
    function showMicrophoneProblem(error) {
        send({
            type: "mic_error",
            detail: String((error && error.name) || error).slice(0, 60),
        });
        cleanup(microphoneHelp(error));
        window.clearTimeout(hideTimer);
        callPanel.classList.remove("hidden");
    }

    // Phones (iPhones above all) only play sound after a tap on this
    // page. A call answered from the popup on another page arrives
    // here without one, so the sound can be blocked: then a big
    // "Tap to hear" button stays on screen until it plays.
    function primeAudio() {
        // Called inside a tap: lets this audio element play later.
        const priming = remoteAudio.play();

        if (priming && priming.catch) {
            priming.catch(function () {
                // Nothing to play yet; the tap still counts.
            });
        }
    }

    function showUnmute(show) {
        if (unmuteBtn) {
            unmuteBtn.hidden = !show;
        }
    }

    function playRemote(stream) {
        remoteAudio.srcObject = stream;
        remoteAudio.muted = false;
        remoteAudio.volume = 1;

        const playing = remoteAudio.play();

        if (playing && playing.catch) {
            playing.then(function () {
                showUnmute(false);
            }).catch(function () {
                showUnmute(true);
            });
        }
    }

    if (unmuteBtn) {
        unmuteBtn.addEventListener("click", function () {
            const playing = remoteAudio.play();

            if (playing && playing.then) {
                playing.then(function () {
                    showUnmute(false);
                }).catch(function () {
                    showUnmute(true);
                });
            } else {
                showUnmute(false);
            }
        });
    }

    function createPeer() {
        // Never more than one connection: an old one would keep
        // sending and playing audio (doubled voice, echo).
        closePeer();

        peer = new RTCPeerConnection({ iceServers });
        pendingCandidates = [];

        localStream.getTracks().forEach(function (track) {
            peer.addTrack(track, localStream);
        });

        peer.ontrack = function (event) {
            playRemote(event.streams[0]);
        };

        peer.onicecandidate = function (event) {
            if (event.candidate && call) {
                send({
                    type: "ice_candidate",
                    call_id: call.id,
                    candidate: event.candidate,
                });
            }
        };

        peer.onconnectionstatechange = function () {
            if (!call) {
                return;
            }

            switch (peer.connectionState) {
            case "connected":
                call.state = "connected";
                setStatus(gettext("Connected"));
                break;
            case "disconnected":
                setStatus(gettext("Reconnecting…"));
                break;
            case "failed":
                hangUp("failed");
                break;
            default:
                break;
            }
        };

        return peer;
    }

    // Connection details can arrive before the other side's
    // offer/answer is in place; keep them until it is.
    async function addCandidate(candidate) {
        if (peer && peer.remoteDescription) {
            try {
                await peer.addIceCandidate(new RTCIceCandidate(candidate));
            } catch (error) {
                console.warn("Skipped a call connection candidate", error);
            }
        } else {
            pendingCandidates.push(candidate);
        }
    }

    async function flushCandidates() {
        const queued = pendingCandidates;
        pendingCandidates = [];

        for (const candidate of queued) {
            await addCandidate(candidate);
        }
    }

    function closePeer() {
        if (peer) {
            peer.ontrack = null;
            peer.onicecandidate = null;
            peer.onconnectionstatechange = null;
            peer.close();
            peer = null;
        }
    }

    function cleanup(message) {
        window.clearTimeout(ringTimer);
        ringTimer = null;
        stopLimit();
        closePeer();
        pendingCandidates = [];

        if (localStream) {
            localStream.getTracks().forEach(function (track) {
                track.stop();
            });
            localStream = null;
        }

        remoteAudio.srcObject = null;
        showUnmute(false);
        call = null;
        updateButtons();
        setStatus(message);
        hidePanelSoon();
    }

    function hangUp(reason) {
        if (!call) {
            callPanel.classList.add("hidden");
            return;
        }

        if (call.id) {
            send({ type: "call_end", call_id: call.id, reason });
        }

        cleanup(END_MESSAGES[reason] || END_MESSAGES.hangup);
    }

    // Placing a call

    openCallBtn.addEventListener("click", async function () {
        if (call) {
            showPanel();
            return;
        }

        primeAudio();
        call = { id: null, role: "caller", state: "placing" };
        showPanel();
        updateButtons();
        setStatus(gettext("Calling…"));

        try {
            // Ask for the microphone first, while the tap counts as
            // the user's permission on phones.
            await getMicrophone();
        } catch (error) {
            showMicrophoneProblem(error);
            return;
        }

        if (!call) {
            return;
        }

        if (!send({ type: "call_invite" })) {
            cleanup(gettext("No connection. Please reload the page."));
        }
    });

    // Answering (from the incoming call popup)

    async function accept(callId) {
        if (call) {
            return;
        }

        primeAudio();
        call = { id: Number(callId), role: "callee", state: "answering" };
        showPanel();
        updateButtons();
        setStatus(gettext("Connecting…"));

        try {
            await getMicrophone();
        } catch (error) {
            send({
                type: "call_end",
                call_id: call.id,
                reason: "no_microphone",
            });
            showMicrophoneProblem(error);
            return;
        }

        if (call && !send({ type: "call_accept", call_id: call.id })) {
            cleanup(gettext("No connection. Please reload the page."));
        }
    }

    acceptBtn.addEventListener("click", function () {
        if (call && call.state === "incoming") {
            const id = call.id;
            call = null;
            accept(id);
        }
    });

    hangUpBtn.addEventListener("click", function () {
        hangUp(call && call.state === "incoming" ? "declined" : "hangup");
    });

    // Messages from the chat socket

    async function onAccepted(data) {
        if (!call || data.call_id !== call.id) {
            return;
        }

        window.clearTimeout(ringTimer);
        startLimit(data.limit_seconds);

        if (call.role === "callee") {
            // Our own answer went through; wait for the offer.
            call.state = "connecting";
            return;
        }

        call.state = "connecting";
        setStatus(gettext("Connecting…"));

        createPeer();
        const offer = await peer.createOffer();
        await peer.setLocalDescription(offer);
        send({ type: "webrtc_offer", call_id: call.id, offer });
    }

    async function onOffer(data) {
        if (!call || call.role !== "callee" || data.call_id !== call.id) {
            return;
        }

        const queued = pendingCandidates;
        createPeer();
        pendingCandidates = queued;

        await peer.setRemoteDescription(
            new RTCSessionDescription(data.offer)
        );
        await flushCandidates();

        const answer = await peer.createAnswer();
        await peer.setLocalDescription(answer);
        send({ type: "webrtc_answer", call_id: call.id, answer });
    }

    async function onAnswer(data) {
        if (
            !call
            || call.role !== "caller"
            || data.call_id !== call.id
            || !peer
        ) {
            return;
        }

        await peer.setRemoteDescription(
            new RTCSessionDescription(data.answer)
        );
        await flushCandidates();
    }

    function handleMessage(data) {
        const fromMe = data.username === currentUser;

        switch (data.type) {
        case "call_ringing":
            if (call && call.role === "caller" && !call.id) {
                call.id = data.call_id;
                ringTimer = window.setTimeout(function () {
                    hangUp("no_answer");
                }, data.ring_seconds * 1000);
            }
            return true;

        case "call_limit":
            if (call && call.role === "caller" && !call.id) {
                cleanup(data.message);
                // Keep the explanation on screen a bit longer.
                window.clearTimeout(hideTimer);
                hideTimer = window.setTimeout(function () {
                    callPanel.classList.add("hidden");
                }, 6000);
            }
            return true;

        case "call_accept":
            onAccepted(data).catch(function (error) {
                console.error(error);
                hangUp("failed");
            });
            return true;

        case "call_end":
            if (call && data.call_id === call.id) {
                cleanup(END_MESSAGES[data.reason] || END_MESSAGES.hangup);
            }
            return true;

        case "webrtc_offer":
            if (!fromMe) {
                onOffer(data).catch(function (error) {
                    console.error(error);
                    hangUp("failed");
                });
            }
            return true;

        case "webrtc_answer":
            if (!fromMe) {
                onAnswer(data).catch(function (error) {
                    console.error(error);
                    hangUp("failed");
                });
            }
            return true;

        case "ice_candidate":
            if (!fromMe && call && data.call_id === call.id) {
                addCandidate(data.candidate);
            }
            return true;

        default:
            return false;
        }
    }

    window.addEventListener("pagehide", function () {
        if (call && call.id) {
            send({ type: "call_end", call_id: call.id, reason: "hangup" });
        }
    });

    // Answered from the popup on another page. On phones the
    // microphone and the sound need a tap on this page, so show the
    // call with its Answer button instead of answering straight away.
    function answerAfterOpening(callId) {
        const touchScreen = window.matchMedia
            && window.matchMedia("(pointer: coarse)").matches;

        if (!touchScreen) {
            accept(callId);
            return;
        }

        if (call) {
            return;
        }

        call = { id: Number(callId), role: "callee", state: "incoming" };
        showPanel();
        updateButtons();
        setStatus(gettext("Tap the green button to answer"));
    }

    window.TwoHobbyCalls = {
        roomId: String(roomId),
        handleMessage,
        accept,
        answerAfterOpening,
    };
}());
