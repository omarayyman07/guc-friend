import "@testing-library/jest-dom/vitest";
import { vi } from "vitest";

// jsdom doesn't implement scrollIntoView; App.jsx calls it to auto-scroll
// the chat on new messages.
if (!Element.prototype.scrollIntoView) {
  Element.prototype.scrollIntoView = () => {};
}

// jsdom has no matchMedia; GSAP's matchMedia (used to honour
// prefers-reduced-motion) needs one. Nothing matches, like a default
// desktop browser with no motion preference.
if (typeof window.matchMedia !== "function") {
  window.matchMedia = (query) => ({
    matches: false,
    media: query,
    onchange: null,
    addEventListener() {},
    removeEventListener() {},
    addListener() {},
    removeListener() {},
    dispatchEvent() {
      return false;
    },
  });
}

// --- Voice: jsdom implements none of the media capture/playback APIs ---

if (typeof window.URL.createObjectURL !== "function") {
  window.URL.createObjectURL = vi.fn(() => "blob:mock");
}
if (typeof window.URL.revokeObjectURL !== "function") {
  window.URL.revokeObjectURL = vi.fn();
}

// HTMLMediaElement.play/pause throw "not implemented" in jsdom.
window.HTMLMediaElement.prototype.play = vi.fn(() => Promise.resolve());
window.HTMLMediaElement.prototype.pause = vi.fn();

// A minimal fake MediaRecorder: start() then stop() -> emits one chunk
// and fires onstop. isTypeSupported is stubbed true for webm.
class FakeMediaRecorder {
  static isTypeSupported() {
    return true;
  }

  constructor(stream) {
    this.stream = stream;
    this.state = "inactive";
    this.ondataavailable = null;
    this.onstop = null;
  }

  start() {
    this.state = "recording";
  }

  stop() {
    this.state = "inactive";
    if (this.ondataavailable) {
      this.ondataavailable({ data: new Blob(["fake-audio"], { type: "audio/webm" }) });
    }
    if (this.onstop) this.onstop();
  }
}

window.MediaRecorder = FakeMediaRecorder;

// getUserMedia: a fake stream whose tracks can be "stopped".
if (!navigator.mediaDevices) {
  navigator.mediaDevices = {};
}
navigator.mediaDevices.getUserMedia = vi.fn(() =>
  Promise.resolve({ getTracks: () => [{ stop: vi.fn() }] })
);

// Web Audio: jsdom has none. A silent fake that satisfies vad.js.
class FakeAnalyser {
  constructor() {
    this.fftSize = 1024;
  }
  getByteTimeDomainData(buf) {
    buf.fill(128); // silence
  }
}
class FakeAudioContext {
  constructor() {
    this.state = "running";
  }
  createMediaStreamSource() {
    return { connect() {}, disconnect() {} };
  }
  createAnalyser() {
    return new FakeAnalyser();
  }
  close() {
    this.state = "closed";
    return Promise.resolve();
  }
}
window.AudioContext = FakeAudioContext;
window.webkitAudioContext = FakeAudioContext;
