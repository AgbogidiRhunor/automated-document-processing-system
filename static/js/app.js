(function () {
  "use strict";

  // Sidebar toggle (mobile) + dismissible messages
  document.addEventListener("click", function (e) {
    if (e.target.closest("[data-sidebar-toggle]")) document.body.classList.toggle("sidebar-open");
    const close = e.target.closest("[data-dismiss]");
    if (close) close.closest(".message").remove();
  });

  // Confirmation modal for any form/button carrying data-confirm
  const modal = document.getElementById("confirm-modal");
  if (modal) {
    const title = document.getElementById("confirm-title");
    const message = document.getElementById("confirm-message");
    let pending = null;

    modal.addEventListener("close", function () {
      if (modal.returnValue === "ok" && pending) {
        const form = pending.form, submitter = pending.submitter;
        pending = null;
        form.dataset.confirmed = "1";
        form.requestSubmit(submitter || undefined);
      }
      pending = null;
      modal.returnValue = "";
    });

    document.addEventListener("submit", function (e) {
      const form = e.target;
      const submitter = e.submitter;
      const source = (submitter && submitter.dataset.confirm !== undefined) ? submitter
                   : (form.dataset.confirm !== undefined ? form : null);
      if (!source || form.dataset.confirmed === "1") return;
      e.preventDefault();
      pending = { form: form, submitter: submitter };
      title.textContent = source.dataset.confirmTitle || "Please confirm";
      message.textContent = source.dataset.confirm;
      modal.showModal();
    }, true);
  }

  // Prevent double submits (forms that manage their own submission opt out)
  document.addEventListener("submit", function (e) {
    if (e.defaultPrevented || e.target.id === "upload-form") return;
    const btn = e.target.querySelector('button[type="submit"]:not([value])');
    if (btn) setTimeout(function () { btn.disabled = true; }, 0);
  });

  // Auto-dismiss success messages
  document.querySelectorAll(".message-success").forEach(function (el) {
    setTimeout(function () { el.remove(); }, 6000);
  });

  // Poll the unread notification count
  const url = document.body.dataset.notifyCountUrl;
  if (url) {
    const update = function () {
      fetch(url, { credentials: "same-origin", headers: { "X-Requested-With": "XMLHttpRequest" } })
        .then(function (r) { return r.ok ? r.json() : null; })
        .then(function (data) {
          if (!data) return;
          document.querySelectorAll("[data-notify-badge]").forEach(function (el) {
            el.textContent = data.unread;
            el.hidden = !data.unread;
          });
        })
        .catch(function () { /* offline: ignore */ });
    };
    setInterval(function () { if (!document.hidden) update(); }, 30000);
  }
})();
