(function () {
  "use strict";
  const form = document.getElementById("upload-form");
  if (!form) return;
  const zone = document.getElementById("dropzone");
  const input = document.getElementById("file-input");
  const list = document.getElementById("upload-list");
  const submit = document.getElementById("upload-submit");
  const maxFiles = parseInt(form.dataset.maxFiles, 10) || 10;
  const maxBytes = (parseInt(form.dataset.maxMb, 10) || 20) * 1024 * 1024;
  let files = [];

  function fmt(bytes) {
    return bytes > 1048576 ? (bytes / 1048576).toFixed(1) + " MB" : Math.max(1, Math.round(bytes / 1024)) + " KB";
  }

  function render() {
    list.innerHTML = "";
    files.forEach(function (item, index) {
      const li = document.createElement("li");
      li.className = "upload-item";
      li.innerHTML = '<div class="upload-name"></div><div class="upload-meta muted small"></div>' +
        '<div class="progress"><div class="progress-bar"></div></div><div class="upload-msg small"></div>' +
        '<button type="button" class="icon-btn sm" aria-label="Remove">✕</button>';
      li.querySelector(".upload-name").textContent = item.file.name;
      li.querySelector(".upload-meta").textContent = fmt(item.file.size);
      const msg = li.querySelector(".upload-msg");
      msg.textContent = item.message || "";
      if (item.state === "error") msg.className += " error";
      if (item.state === "done") msg.className += " ok";
      li.querySelector(".progress-bar").style.width = (item.progress || 0) + "%";
      const remove = li.querySelector("button");
      remove.disabled = item.state === "uploading";
      remove.addEventListener("click", function () { files.splice(index, 1); render(); });
      if (item.url) { const a = document.createElement("a"); a.href = item.url; a.textContent = "Open"; li.querySelector(".upload-meta").append(" · ", a); }
      list.append(li);
    });
  }

  function add(newFiles) {
    for (const file of newFiles) {
      if (files.length >= maxFiles) break;
      const item = { file: file, state: "ready", progress: 0, message: "" };
      if (file.size > maxBytes) { item.state = "error"; item.message = "Larger than " + form.dataset.maxMb + " MB."; }
      files.push(item);
    }
    render();
  }

  ["dragenter", "dragover"].forEach(function (ev) {
    zone.addEventListener(ev, function (e) { e.preventDefault(); zone.classList.add("over"); });
  });
  ["dragleave", "drop"].forEach(function (ev) {
    zone.addEventListener(ev, function (e) { e.preventDefault(); zone.classList.remove("over"); });
  });
  zone.addEventListener("drop", function (e) { add(e.dataTransfer.files); });
  zone.addEventListener("click", function (e) { if (e.target !== input) input.click(); });
  zone.addEventListener("keydown", function (e) { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); input.click(); } });
  input.addEventListener("change", function () { add(input.files); input.value = ""; });

  function uploadOne(item) {
    return new Promise(function (resolve) {
      const data = new FormData();
      data.append("files", item.file);
      data.append("csrfmiddlewaretoken", form.querySelector("[name=csrfmiddlewaretoken]").value);
      data.append("category", form.querySelector("[name=category]").value);
      data.append("collection", form.querySelector("[name=collection]").value);
      const xhr = new XMLHttpRequest();
      xhr.open("POST", form.dataset.uploadUrl);
      xhr.setRequestHeader("X-Requested-With", "XMLHttpRequest");
      item.state = "uploading";
      xhr.upload.onprogress = function (e) {
        if (e.lengthComputable) { item.progress = Math.round(e.loaded / e.total * 100); render(); }
      };
      xhr.onload = function () {
        let payload = {};
        try { payload = JSON.parse(xhr.responseText); } catch (err) { /* ignore */ }
        item.progress = 100;
        item.message = payload.message || "Upload failed.";
        item.url = payload.url;
        item.state = payload.ok ? "done" : (payload.status === "duplicate" ? "error" : "error");
        render(); resolve();
      };
      xhr.onerror = function () { item.state = "error"; item.message = "Network error."; render(); resolve(); };
      xhr.send(data);
    });
  }

  form.addEventListener("submit", async function (e) {
    if (!files.length) {
      if (input.files && input.files.length) return; // plain form fallback
      e.preventDefault();
      return;
    }
    e.preventDefault();
    submit.disabled = true;
    submit.textContent = "Uploading…";
    for (const item of files) {
      if (item.state === "ready") await uploadOne(item);
    }
    const ok = files.filter(function (i) { return i.state === "done"; }).length;
    submit.disabled = false;
    submit.textContent = "Upload more";
    if (ok) {
      const link = document.createElement("a");
      link.className = "btn btn-primary";
      link.href = form.dataset.uploadUrl.replace("upload/", "");
      link.textContent = "View library";
      if (!document.getElementById("to-library")) { link.id = "to-library"; submit.parentNode.append(link); }
    }
  });
})();
