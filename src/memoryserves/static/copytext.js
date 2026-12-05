/* Copy the text of an <input> to the clipboard (the connection-string "Copy" buttons).
 *
 * copyText(input, clipboard, doc) returns a Promise of true (copied) or false. It tries the async
 * clipboard first (`clipboard` is navigator.clipboard in a secure context, else null) and falls
 * back to document.execCommand("copy") when that is missing, throws or is rejected (permission
 * denied, page not focused). The input's text is left selected so a failed copy can still be done
 * with Ctrl+C. Loaded before memoryserves.js; tests/js/copytext.test.js runs it under Node.
 */
(function (root) {
    "use strict";

    function legacyCopy(doc) {
        try {
            return !!doc.execCommand("copy");
        } catch (e) {
            return false;
        }
    }

    function copyText(input, clipboard, doc) {
        input.select();
        if (clipboard && clipboard.writeText) {
            try {
                return Promise.resolve(clipboard.writeText(input.value)).then(
                    function () { return true; },
                    function () { input.select(); return legacyCopy(doc); }
                );
            } catch (e) {
                // fall through to the fallback
            }
        }
        return Promise.resolve(legacyCopy(doc));
    }

    if (typeof module !== "undefined" && module.exports) {
        module.exports = { copyText: copyText };
    } else {
        root.copyText = copyText;
    }
})(typeof window !== "undefined" ? window : this);
