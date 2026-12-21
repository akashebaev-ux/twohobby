/* jshint esversion: 11 */

/**
 * Cookie notice: shown once, until the visitor taps OK.
 * Information only, since TwoHobby sets no tracking cookies.
 */
(function () {
    "use strict";

    const KEY = "cookieNoticeSeen";
    const notice = document.getElementById("cookie-notice");

    if (!notice) {
        return;
    }

    try {
        if (localStorage.getItem(KEY)) {
            return;
        }
    } catch (error) {
        // Storage blocked: show the notice anyway.
    }

    notice.hidden = false;

    document.getElementById("cookie-notice-ok").addEventListener(
        "click",
        function () {
            notice.hidden = true;

            try {
                localStorage.setItem(KEY, "1");
            } catch (error) {
                // Nothing to remember it in; it shows again next time.
            }
        }
    );
}());
