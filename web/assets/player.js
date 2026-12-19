"use strict";

const slideFrame = document.querySelector("#screen");
const playerStatus = document.querySelector("#player-status");
const fullscreen = document.querySelector("#fullscreen");
const highlightMs = 10_000;
const highlights = [];
let media = [];
let hasPlaylist = false;
let duration = 8000;
let currentId;
let carouselMedia;
let advanceTimer;
let advanceAt;
let controlsTimer;
let advancing = false;
let highlighting = false;
let activeHighlight;

function showStatus(message) {
    if (playerStatus.textContent !== message) playerStatus.textContent = message;
    playerStatus.hidden = false;
}

function showMedia(element) {
    const previous = slideFrame.firstChild;
    if (previous !== element) {
        if (previous instanceof HTMLVideoElement) previous.pause();
        slideFrame.replaceChildren(element);
    }
    playerStatus.hidden = true;
}

function clearSlide() {
    const element = slideFrame.firstChild;
    if (element instanceof HTMLVideoElement) element.pause();
    slideFrame.replaceChildren();
}

async function loadImage({ id, name }) {
    const image = new Image();
    image.alt = name;
    image.src = `/media/${id}`;
    let timeout;
    try {
        await Promise.race([
            image.decode(),
            new Promise((_, reject) => {
                timeout = setTimeout(() => reject(new Error("Délai de chargement dépassé")), 6000);
            }),
        ]);
        return image;
    } catch {
        image.removeAttribute("src");
        return null;
    } finally {
        clearTimeout(timeout);
    }
}

function loadVideo({ id, name }) {
    const video = document.createElement("video");
    video.muted = true;
    video.playsInline = true;
    video.preload = "auto";
    video.setAttribute("aria-label", name);
    return new Promise((resolve) => {
        const timeout = setTimeout(fail, 6000);
        function finish(element) {
            clearTimeout(timeout);
            video.oncanplay = null;
            video.onerror = null;
            resolve(element);
        }
        function fail() {
            finish(null);
            video.removeAttribute("src");
            video.load();
        }
        video.oncanplay = () => finish(video);
        video.onerror = fail;
        video.src = `/media/${id}`;
        video.load();
    });
}

function loadMedia(item) {
    return item.media_type.startsWith("video/") ? loadVideo(item) : loadImage(item);
}

function playVideo(video, callback) {
    function finish() {
        if (video.onended !== finish) return;
        video.onended = null;
        video.onerror = null;
        callback();
    }
    video.onended = finish;
    video.onerror = finish;
    video.play().catch((error) => {
        if (error.name !== "AbortError") finish();
    });
    return finish;
}

function showCarousel() {
    showMedia(carouselMedia);
    const video = carouselMedia;
    if (video instanceof HTMLVideoElement) {
        playVideo(video, () => {
            if (carouselMedia !== video) return;
            carouselMedia = undefined;
            if (!highlighting) scheduleAdvance(0);
        });
    }
}

async function advance() {
    advanceTimer = undefined;
    if (!media.length || advancing || highlighting) return;
    advancing = true;
    const queue = media;
    const currentIndex = queue.findIndex((item) => item.id === currentId);
    try {
        for (let offset = 1; offset <= queue.length; offset += 1) {
            const candidate = queue[(currentIndex + offset) % queue.length];
            if (candidate.id === currentId && carouselMedia) break;
            const element = await loadMedia(candidate);
            if (highlighting) return;
            if (element && media.some((entry) => entry.id === candidate.id)) {
                carouselMedia = element;
                currentId = candidate.id;
                showCarousel();
                return;
            }
        }
        if (!carouselMedia && media.length) {
            showStatus("En attente d’un média lisible…");
        }
    } finally {
        advancing = false;
        if (media.length && !highlighting && !(carouselMedia instanceof HTMLVideoElement)) {
            scheduleAdvance(duration);
        }
    }
}

function scheduleAdvance(delay) {
    advanceAt = performance.now() + delay;
    advanceTimer = setTimeout(advance, delay);
}

async function playHighlights() {
    highlighting = true;
    let remaining = advanceTimer === undefined ? 0 : Math.max(0, advanceAt - performance.now());
    clearTimeout(advanceTimer);
    advanceTimer = undefined;
    if (carouselMedia instanceof HTMLVideoElement) carouselMedia.pause();
    while (highlights.length) {
        const candidate = highlights.shift();
        if (!media.some((entry) => entry.id === candidate.id)) continue;
        const element = await loadMedia(candidate);
        if (!element || !media.some((entry) => entry.id === candidate.id)) continue;

        showMedia(element);
        if (!(element instanceof HTMLVideoElement)) {
            // The first image also starts the regular carousel when the queue was empty.
            if (!carouselMedia && candidate.id === media[0].id) {
                carouselMedia = element;
                currentId = candidate.id;
                remaining = duration;
            }
        }
        await new Promise((resolve) => {
            let finish;
            if (element instanceof HTMLVideoElement) {
                finish = playVideo(element, resolve);
            } else {
                const timer = setTimeout(resolve, highlightMs);
                finish = () => {
                    clearTimeout(timer);
                    resolve();
                };
            }
            activeHighlight = { id: candidate.id, finish };
        });
        activeHighlight = undefined;
    }
    highlighting = false;
    if (carouselMedia) showCarousel();
    if (media.length && !advancing && !(carouselMedia instanceof HTMLVideoElement)) {
        scheduleAdvance(carouselMedia ? remaining : 0);
    }
}

async function pollQueue() {
    try {
        const response = await fetch("/api/media", { signal: AbortSignal.timeout(6000) });
        if (!response.ok) throw new Error();
        const playlist = await response.json();
        const previous = new Set(media.map((item) => item.id));
        media = playlist.media;
        const available = new Set(media.map((item) => item.id));
        duration = playlist.duration * 1000;
        if (currentId !== undefined && !available.has(currentId)) {
            currentId = undefined;
            carouselMedia = undefined;
            clearTimeout(advanceTimer);
            advanceTimer = undefined;
            if (!activeHighlight) clearSlide();
        }
        if (activeHighlight && !available.has(activeHighlight.id)) {
            clearSlide();
            activeHighlight.finish();
        }
        if (hasPlaylist) {
            for (const item of media) {
                if (!previous.has(item.id)) highlights.push(item);
            }
        }
        hasPlaylist = true;
        if (media.length) {
            if (!highlighting) {
                if (highlights.length) void playHighlights();
                else if (advanceTimer === undefined && !advancing && !(carouselMedia instanceof HTMLVideoElement)) {
                    void advance();
                }
            }
        } else {
            clearTimeout(advanceTimer);
            advanceTimer = undefined;
            currentId = undefined;
            carouselMedia = undefined;
            highlights.length = 0;
            clearSlide();
            showStatus("En attente de médias…");
        }
    } catch {
        if (!playerStatus.hidden) {
            showStatus("Connexion interrompue. Nouvelle tentative en cours…");
        }
    } finally {
        setTimeout(pollQueue, 750);
    }
}

function showControls() {
    document.body.classList.add("controls-visible");
    clearTimeout(controlsTimer);
    controlsTimer = setTimeout(() => document.body.classList.remove("controls-visible"), 3000);
}

const kiosk = new URLSearchParams(location.search).get("kiosk") === "1";
document.body.classList.toggle("kiosk", kiosk);

if (document.fullscreenEnabled && !kiosk) {
    fullscreen.hidden = false;
    fullscreen.addEventListener("click", async () => {
        try {
            await document.documentElement.requestFullscreen();
        } catch {
            fullscreen.textContent = "Utilisez le plein écran du navigateur";
        }
    });
    document.addEventListener("pointermove", showControls);
    document.addEventListener("pointerdown", showControls);
    showControls();
}

void pollQueue();
