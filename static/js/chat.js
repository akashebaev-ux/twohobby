/* jshint esversion: 11 */
/* global roomId, currentUser,
handleCallAccepted, handleWebRTCOffer,
handleWebRTCAnswer, handleIceCandidate */


const protocol =
    window.location.protocol === "https:" ? "wss://" : "ws://";

window.chatSocket = new WebSocket(
    protocol + window.location.host + "/ws/chat/" + roomId + "/"
);

window.chatSocket.onopen = function() {

    if (sessionStorage.getItem("acceptIncomingCall") === "true") {

        sessionStorage.removeItem("acceptIncomingCall");

        document.getElementById("call-panel")
            .classList.remove("hidden");

        document.getElementById("call-status").innerText =
            "Connecting...";

        window.chatSocket.send(JSON.stringify({
            type: "call_accept"
        }));
    }
};


window.chatSocket.onmessage = function(e) {
    const data = JSON.parse(e.data);

    if (data.type === "call_limit") {
        alert(data.message);
        return;
    }

    if (
        data.type === "incoming_call" &&
        data.username &&
        data.username !== currentUser
    ) {
        document.getElementById("call-panel")
            .classList.remove("hidden");

        document.getElementById("call-status").innerText =
            `${data.username} is calling...`;

        return;
    }

    if (
        data.type === "call_accept" &&
        data.username !== currentUser
    ) {
        handleCallAccepted();
        return;
    }

    if (data.type === "image") {
        const messageClass =
            data.username === currentUser ? "my-message" : "their-message";

        const image = document.createElement("img");
        image.src = String(data.image_url).replace(
            "/upload/",
            "/upload/f_auto,q_auto,w_300,h_300,c_fill,g_auto/"
        );
        image.loading = "lazy";
        image.className = "chat-image";
        image.alt = "Chat image";
        image.addEventListener("load", scrollToBottom);

        appendMessage(messageClass, image);
        scrollToBottom();
        return;
    }

    if (
        data.username === currentUser &&
        [
            "webrtc_offer",
            "webrtc_answer",
            "ice_candidate"
        ].includes(data.type)
    ) {
        return;
    }

    if (data.type === "webrtc_offer") {
        handleWebRTCOffer(data.offer);
        return;
    }

    if (data.type === "webrtc_answer") {
        handleWebRTCAnswer(data.answer);
        return;
    }

    if (data.type === "ice_candidate") {
        handleIceCandidate(data.candidate);
        return;
    }

    if (data.type !== "chat_message") {
        return;
    }

    const messageClass =
        data.username === currentUser ? "my-message" : "their-message";

    // Built with textContent: a message is text, never HTML.
    const text = document.createElement("p");
    text.textContent = data.message;

    appendMessage(messageClass, text);
    scrollToBottom();
};

function appendMessage(messageClass, content) {
    const chatLog = document.querySelector("#chat-log");
    const bubble = document.createElement("div");
    const time = document.createElement("span");

    bubble.className = `chat-message ${messageClass}`;
    time.textContent = new Date().toLocaleTimeString([], {
        hour: "2-digit",
        minute: "2-digit"
    });
    bubble.append(content, time);

    const empty = chatLog.querySelector(".empty-chat");

    if (empty) {
        empty.remove();
    }

    chatLog.appendChild(bubble);
}

const sendButton = document.querySelector("#chat-message-submit");

function sendMessage() {
    const messageInput = document.querySelector("#chat-message-input");
    const message = messageInput.value.trim();
    const imageInput = document.querySelector("#chat-image-input");
    const image = imageInput.files[0];

    if (image && image.size > 2 * 1024 * 1024) {
        alert("Image must be smaller than 2MB.");
        return;
    }

    if (message === "" && !image) {
        return;
    }

    if (window.chatSocket.readyState !== WebSocket.OPEN) {
        window.location.reload();
        return;
    }

    window.chatSocket.send(JSON.stringify({
        message: message,
        is_voice: false
    }));

    messageInput.value = "";
    messageInput.focus();
    scrollToBottom();
}

sendButton.addEventListener("click", sendMessage);

// Like WhatsApp: tapping Send must not take focus from the
// text field, or the keyboard closes after every message.
["pointerdown", "mousedown"].forEach(function(type) {
    sendButton.addEventListener(type, function(e) {
        e.preventDefault();
    });
});

document.querySelector("#chat-message-input").addEventListener(
    "keydown",
    function(e) {
        if (e.key === "Enter" && !e.isComposing) {
            e.preventDefault();
            sendMessage();
        }
    }
);

function scrollToBottom() {
    const chatLog = document.querySelector("#chat-log");

    if (!chatLog) {
        return;
    }

    function doScroll() {
        chatLog.scrollTop = chatLog.scrollHeight;
    }

    requestAnimationFrame(doScroll);
    setTimeout(doScroll, 50);
    setTimeout(doScroll, 150);
    setTimeout(doScroll, 400);
    setTimeout(doScroll, 800);
}

const messageInput = document.querySelector("#chat-message-input");

function isNearBottom() {
    const chatLog = document.querySelector("#chat-log");

    return !chatLog || (
        chatLog.scrollHeight - chatLog.scrollTop - chatLog.clientHeight < 120
    );
}

/*
 * Keep the input bar right above the on-screen keyboard.
 * Mobile browsers don't shrink 100dvh when the keyboard opens
 * (iOS Safari also scrolls the whole page up instead), so the
 * chat takes its height from the visible viewport and the page
 * is pinned at the top.
 */
function fitChatToViewport() {
    const viewport = window.visualViewport;

    if (!viewport) {
        return;
    }

    const stickToBottom = isNearBottom();

    document.documentElement.style.setProperty(
        "--chat-height",
        `${Math.round(viewport.height)}px`
    );

    if (window.scrollY !== 0) {
        window.scrollTo(0, 0);
    }

    if (stickToBottom) {
        scrollToBottom();
    }
}

if (window.visualViewport) {
    window.visualViewport.addEventListener("resize", fitChatToViewport);
    window.visualViewport.addEventListener("scroll", fitChatToViewport);
    fitChatToViewport();
}

if (messageInput) {
    messageInput.addEventListener("focus", function() {
        setTimeout(fitChatToViewport, 50);
        setTimeout(fitChatToViewport, 300);
    });

    messageInput.addEventListener("blur", function() {
        setTimeout(fitChatToViewport, 300);
    });
}

window.addEventListener("load", function() {
    scrollToBottom();
});

window.addEventListener("pageshow", function() {

    if (messageInput) {
        messageInput.disabled = false;
    }
    
    scrollToBottom();
});
