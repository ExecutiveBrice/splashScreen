"use strict";

const picker = document.querySelector("#files");
const dropZone = document.querySelector("#drop-zone");
const queue = document.querySelector("#media-queue");
const count = document.querySelector("#media-count");
const queueStatus = document.querySelector("#queue-status");
const deleteError = document.querySelector("#delete-error");
const uploadStatus = document.querySelector("#upload-status");
const errors = document.querySelector("#errors");
const maxVideoBytes = 50_000_000;
const deleting = new Set();
let renderedMedia = [];
let queueVersion = 0;

function showQueueStatus(message) {
    if (queueStatus.textContent !== message) queueStatus.textContent = message;
    queueStatus.hidden = false;
}

function renderQueue(media) {
    const focused = document.activeElement;
    count.textContent = media.length === 1 ? "1 média" : `${media.length} médias`;
    count.hidden = false;
    queue.hidden = media.length === 0;
    if (media.length) queueStatus.hidden = true;
    else showQueueStatus("La file est vide.");

    if (media.length === renderedMedia.length && media.every((item, index) => item.id === renderedMedia[index].id)) {
        return;
    }
    const focusedIndex = Array.from(queue.children).indexOf(focused?.parentElement);
    renderedMedia = media;

    queue.replaceChildren(...media.map(({ id, name, media_type }) => {
        const row = document.createElement("li");
        const preview = new Image();
        preview.alt = "";
        preview.loading = "lazy";
        preview.src = `/media/${id}?preview=1`;
        const label = document.createElement("span");
        label.textContent = name;
        if (media_type.startsWith("video/")) {
            const type = document.createElement("small");
            type.className = "queue-type";
            type.textContent = "Vidéo";
            label.append(type);
        }
        const remove = document.createElement("button");
        remove.type = "button";
        remove.className = "queue-delete";
        remove.dataset.id = id;
        remove.title = "Supprimer";
        remove.setAttribute("aria-label", `Supprimer ${name}`);
        if (deleting.has(id)) remove.setAttribute("aria-disabled", "true");
        remove.addEventListener("click", () => void deleteMedia(id, name, remove));
        row.append(preview, label, remove);
        return row;
    }));

    if (focusedIndex !== -1) {
        const buttons = Array.from(queue.querySelectorAll("button"));
        const next = buttons.find((button) => button.dataset.id === focused.dataset.id)
            ?? buttons[Math.min(focusedIndex, buttons.length - 1)] ?? picker;
        next.focus();
    }
}

async function deleteMedia(id, name, button) {
    if (deleting.has(id) || !window.confirm(`Supprimer « ${name} » de la file de diffusion ?`)) return;
    deleting.add(id);
    button.setAttribute("aria-disabled", "true");
    deleteError.textContent = "";
    try {
        const response = await fetch(`/api/media/${id}`, {
            method: "DELETE",
            headers: { "X-SplashScreen-Delete": "1" },
            signal: AbortSignal.timeout(6000),
        });
        if (!response.ok) throw new Error();
        queueVersion += 1;
        renderQueue(renderedMedia.filter((item) => item.id !== id));
    } catch {
        deleteError.textContent = `Impossible de supprimer « ${name} ». Réessayez.`;
    } finally {
        deleting.delete(id);
        queue.querySelector(`button[data-id="${CSS.escape(id)}"]`)?.removeAttribute("aria-disabled");
    }
}

async function pollQueue() {
    const version = queueVersion;
    try {
        const response = await fetch("/api/media", { signal: AbortSignal.timeout(6000) });
        if (!response.ok) throw new Error();
        const { media } = await response.json();
        if (version === queueVersion) renderQueue(media);
    } catch {
        if (version === queueVersion) showQueueStatus("Connexion interrompue. Nouvelle tentative en cours…");
    } finally {
        setTimeout(pollQueue, 2000);
    }
}

async function upload(files) {
    if (!files.length || picker.disabled) return;
    picker.disabled = true;
    uploadStatus.hidden = false;
    errors.replaceChildren();
    errors.hidden = true;
    let added = 0;

    try {
        for (const [index, file] of files.entries()) {
            uploadStatus.textContent = `Envoi du fichier ${index + 1} sur ${files.length}…`;
            try {
                const isVideo = file.type.startsWith("video/") || /\.(mp4|webm)$/i.test(file.name);
                if (isVideo && file.size > maxVideoBytes) throw new Error("La vidéo dépasse 50 Mo.");
                const query = new URLSearchParams({ name: file.name });
                const endpoint = isVideo ? "videos" : "images";
                const response = await fetch(`/api/${endpoint}?${query}`, {
                    method: "POST",
                    headers: { "X-SplashScreen-Upload": "1" },
                    body: file,
                    signal: AbortSignal.timeout(120_000),
                });
                if (!response.ok) {
                    const { detail } = await response.json();
                    throw new Error(typeof detail === "string" ? detail : "Fichier refusé.");
                }
                added += 1;
            } catch (error) {
                const failure = document.createElement("li");
                const detail = error instanceof TypeError || error.name === "TimeoutError"
                    || error instanceof SyntaxError ? "Envoi interrompu." : error.message;
                failure.textContent = `${file.name} — ${detail}`;
                errors.append(failure);
                errors.hidden = false;
            }
        }
        uploadStatus.textContent = added === 1 ? "1 média ajouté." : `${added} médias ajoutés.`;
    } finally {
        picker.disabled = false;
    }
}

picker.addEventListener("change", () => {
    const files = Array.from(picker.files);
    picker.value = "";
    void upload(files);
});

dropZone.addEventListener("dragover", (event) => {
    event.preventDefault();
    event.dataTransfer.dropEffect = picker.disabled ? "none" : "copy";
    dropZone.classList.toggle("is-dragging", !picker.disabled);
});

dropZone.addEventListener("dragleave", (event) => {
    if (!dropZone.contains(event.relatedTarget)) dropZone.classList.remove("is-dragging");
});

dropZone.addEventListener("drop", (event) => {
    event.preventDefault();
    dropZone.classList.remove("is-dragging");
    void upload(Array.from(event.dataTransfer.files));
});

void pollQueue();
