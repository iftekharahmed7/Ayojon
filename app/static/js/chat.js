// Module 2, feature 4 - small helpers for the AI chat page. HTMX sends the questions.

function scrollChatToEnd() {
  var log = document.getElementById("chat-log");
  if (log) { log.scrollTop = log.scrollHeight; }
}

document.addEventListener("DOMContentLoaded", scrollChatToEnd);
document.addEventListener("htmx:afterSwap", scrollChatToEnd);

// The server sends "chatSent" after an answer was saved: empty the box, ready for the next question.
document.addEventListener("chatSent", function () {
  var box = document.getElementById("chat-message");
  if (box) { box.value = ""; box.disabled = false; box.focus(); }
});

// Suggestion buttons fill the question box.
document.addEventListener("click", function (event) {
  var button = event.target.closest("[data-suggest]");
  var box = document.getElementById("chat-message");
  if (!button || !box) { return; }
  box.value = button.getAttribute("data-suggest");
  box.focus();
});

// Enter sends, Shift+Enter makes a new line.
document.addEventListener("keydown", function (event) {
  if (event.target.id !== "chat-message" || event.key !== "Enter" || event.shiftKey || event.isComposing) { return; }
  event.preventDefault();
  if (event.target.form && event.target.value.trim()) { event.target.form.requestSubmit(); }
});
