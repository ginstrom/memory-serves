/* Memory Serves page behaviour (jQuery 3.7 / jQuery UI 1.13).
 *
 * Replaces the per-template scripts of 2.1.3. Pages work without it: every action is a
 * plain link or form, and this only adds toggles, dialogs, copy buttons and in-place edits.
 * Text from the server is inserted with .text(); record HTML comes from the server's
 * sanitising filter (source_html etc.).
 */
$(function () {
    "use strict";

    function toggleLabel($link, shown, hidden) {
        $link.text($link.text() === shown ? hidden : shown);
    }

    // Record details and edit forms (browse and search pages)
    $(document).on("click", "a.details-toggle", function (event) {
        event.preventDefault();
        var num = $(this).data("num");
        $("#item_" + num).toggle("blind");
        toggleLabel($(this), "Details >>", "<< Hide");
    });

    $(document).on("click", "a.edit-toggle", function (event) {
        event.preventDefault();
        $("#edit_form_" + $(this).data("num")).toggle("blind");
    });

    $(document).on("submit", "form.inplace-edit", function (event) {
        event.preventDefault();
        var $form = $(this);
        var num = $form.data("num");
        $.ajax({
            url: $form.attr("action"),
            method: "POST",
            data: $form.serialize(),
            dataType: "json"
        }).done(function (data) {
            $("#message_field").empty().append($("<div class='success'></div>").text(data.message));
            $form.toggle("blind");
            $("#mainsource_" + num).html(data.source_html);
            $("#maintrans_" + num).html(data.trans_html);
            $("#source_" + num).html(data.source_html);
            $("#trans_" + num).html(data.trans_html);
            $("#context_" + num).html(data.context_html);
            $("#rel_" + num).text(data.reliability);
            $("#val_" + num).text(data.validated);
            $("#created_" + num).text(data.date_created);
            $("#created_by_" + num).text(data.created_by);
            $("#modified_" + num).text(data.last_modified);
            $("#modified_by_" + num).text(data.modified_by);
            $("#row_" + num + ", #row_b" + num).effect("highlight", {}, 2500);
        }).fail(function (xhr) {
            var message = (xhr.responseJSON && xhr.responseJSON.message) || "The record was not saved.";
            $("#message_field").empty().append($("<div class='error'></div>").text(message));
        });
    });

    // Confirm before deleting a memory or glossary
    $(document).on("submit", "form.confirm-delete", function (event) {
        var form = this;
        var $dialog = $("#" + $(form).data("dialog"));
        if (!$dialog.length) {
            return true;
        }
        event.preventDefault();
        $dialog.dialog({
            resizable: true,
            height: "auto",
            modal: true,
            buttons: {
                "Delete": function () {
                    $(this).dialog("close");
                    form.submit();
                },
                "Cancel": function () {
                    $(this).dialog("close");
                }
            }
        });
        return false;
    });

    // Copy a connection string
    $(document).on("click", "button.copy", function () {
        var input = $(this).siblings("input.connection").get(0);
        if (!input) {
            return;
        }
        var $button = $(this);
        copyText(input, window.isSecureContext ? navigator.clipboard : null, document).then(function (copied) {
            // On failure the text stays selected, so Ctrl+C still works.
            $button.text(copied ? "Copied" : "Press Ctrl+C");
            setTimeout(function () { $button.text("Copy"); }, 1500);
        });
    });

    // Search and replace help
    $(document).on("click", "#showhelp", function (event) {
        event.preventDefault();
        $("#help_details").toggle("blind");
        var $link = $(this);
        if (!$link.data("label")) {
            $link.data("label", $link.text());
        }
        $link.text($link.text() === $link.data("label") ? "<< Hide Help" : $link.data("label"));
    });

    $("#tofind, #replacefrom, #source").first().trigger("focus");
});
