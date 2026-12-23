/** Sign up, log in and account settings: every <form data-url> posts JSON. */
"use strict";

(() => {
  async function send(url, method, body) {
    const response = await fetch(url, {
      method,
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body || {}),
    }).catch(() => { throw new Error("Cannot reach the server. Try again."); });
    const data = await response.json().catch(() => ({}));
    if (!response.ok) throw new Error(data.error || "Something went wrong. Try again.");
    return data;
  }

  function show(form, text, failed) {
    const note = form.querySelector(".note");
    note.textContent = text || "";
    note.classList.toggle("error-note", Boolean(failed));
    note.hidden = !text;
  }

  for (const form of document.querySelectorAll("form[data-url]")) {
    form.addEventListener("submit", async (event) => {
      event.preventDefault();
      const button = form.querySelector("[type=submit]");
      show(form, "");
      button.disabled = true;
      try {
        const data = await send(form.dataset.url, form.dataset.method || "POST",
          Object.fromEntries(new FormData(form)));
        const next = form.dataset.then;
        if (next === "reload") location.reload();
        else if (next) location.assign(next);
        else show(form, data.message);
      } catch (error) {
        show(form, error.message, true);
      }
      button.disabled = false;
    });
  }

  document.getElementById("logout")?.addEventListener("click", async () => {
    await send("/api/auth/logout", "POST");
    location.assign("/");
  });
})();
