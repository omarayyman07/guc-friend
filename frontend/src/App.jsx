import { useEffect, useRef, useState } from "react";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import "./App.css";
import { createRecorder, isRecordingSupported, playAudioBlob } from "./voice";
import { parseSseChunk } from "./sse";
import VoiceMode from "./VoiceMode";
import { createBrowserSpeaker, createSpeechPlayer } from "./voice/speaker";
import { createPlaybackQueue } from "./voice/playback-queue";
import { finalChunk, splitSpeechChunks } from "./voice/chunker";
import InboxPanel from "./InboxPanel";
import { BrandMark, CloseIcon, CopyIcon, RefreshIcon, SendIcon, StopIcon } from "./Icon";
import GlassSurface from "./components/GlassSurface";
import LightField from "./components/LightField";
import { gsap, prefersReducedMotion, SplitText, useGSAP, useLenis } from "./motion";

// Dev talks to the separate uvicorn port. A production build defaults to
// same-origin ("" -> "/ask"), which is what lets one service serve both
// the API and this bundle. VITE_API_URL overrides either.
const API_URL =
  import.meta.env.VITE_API_URL ?? (import.meta.env.DEV ? "http://127.0.0.1:8000" : "");
const REQUEST_TIMEOUT_MS = 15000;
const TOKEN_STORAGE_KEY = "guc_friend_token";

function getStoredToken() {
  try {
    return localStorage.getItem(TOKEN_STORAGE_KEY);
  } catch {
    return null;
  }
}

function storeToken(token) {
  try {
    if (token) {
      localStorage.setItem(TOKEN_STORAGE_KEY, token);
    } else {
      localStorage.removeItem(TOKEN_STORAGE_KEY);
    }
  } catch {
    // Storage may be unavailable (private browsing, etc.) -- the
    // session still works for this tab via in-memory state.
  }
}

function authHeaders() {
  const token = getStoredToken();
  return token ? { Authorization: `Bearer ${token}` } : {};
}

// Set by App() on mount so any fetch (including the raw streaming one
// below fetchWithTimeout) can react to a 401 by logging the user out,
// without every call site needing its own check.
let unauthorizedHandler = () => {};

function setUnauthorizedHandler(handler) {
  unauthorizedHandler = handler;
}

const INITIAL_MESSAGE = {
  role: "assistant",
  content:
    "Hi! I'm GUC Friend 👋\n\nAsk me anything about GUC, your courses, regulations, or university documents.",
};

// Categories the knowledge base can genuinely be asked about -- kept to
// what the backend's documents actually cover, no invented promises.
const EMPTY_STATE_CATEGORIES = [
  "Courses",
  "Registration",
  "Graduation",
  "Regulations",
  "Campus",
];

const FEEDBACK_REASONS = [
  "Incorrect answer",
  "Wrong source",
  "Missing information",
  "Poor understanding",
  "Other",
];

async function fetchWithTimeout(url, options = {}, timeoutMs = REQUEST_TIMEOUT_MS) {
  const controller = new AbortController();
  const timeoutId = setTimeout(() => controller.abort(), timeoutMs);
  const hadToken = Boolean(getStoredToken());

  try {
    const response = await fetch(url, {
      ...options,
      headers: { ...authHeaders(), ...(options.headers || {}) },
      signal: controller.signal,
    });

    // Only treat this as "your session expired," not "wrong password" --
    // a 401 with no token attached (e.g. a failed login attempt) isn't
    // a session to log out of.
    if (response.status === 401 && hadToken) {
      unauthorizedHandler();
    }

    return response;
  } finally {
    clearTimeout(timeoutId);
  }
}

function isNetworkFailure(error) {
  return error instanceof TypeError;
}

async function readServerErrorMessage(response) {
  try {
    const data = await response.json();
    return typeof data?.error?.message === "string" ? data.error.message : null;
  } catch {
    return null;
  }
}

function describeError(error) {
  if (error.userMessage) {
    return error.userMessage;
  }

  if (error.name === "AbortError") {
    return "That took too long to respond. Please try again.";
  }

  if (isNetworkFailure(error)) {
    return "Couldn't reach the GUC Friend backend. Make sure it's running.";
  }

  const match = /^HTTP (\d+)$/.exec(error.message || "");

  if (match) {
    const status = match[1];

    if (status === "404") return "That chat couldn't be found — it may have been deleted.";
    if (status === "400") return "That request wasn't valid. Please try rephrasing your question.";
    if (status === "429") return "You're sending questions too quickly. Please wait a moment and try again.";
    if (status.startsWith("5")) return "The server ran into a problem generating a response. Please try again.";

    return `Something went wrong (HTTP ${status}). Please try again.`;
  }

  return "Something went wrong. Please try again.";
}

function verificationLabel(verification) {
  // GENERAL = answered without GUC documents (general knowledge or a
  // guess the answer itself labels), so there was nothing to verify.
  if (!verification || verification.status === "SUPPORTED" || verification.status === "GENERAL") {
    return null;
  }

  if (verification.status === "PARTIALLY_SUPPORTED") {
    return "Partially supported by sources";
  }

  return "Could not be fully verified against sources";
}

function formatSeconds(total) {
  const m = Math.floor(total / 60);
  const s = total % 60;
  return `${m}:${String(s).padStart(2, "0")}`;
}

function App() {
  const [token, setToken] = useState(() => getStoredToken());
  const [authMode, setAuthMode] = useState("login");
  const [authEmail, setAuthEmail] = useState("");
  const [authPassword, setAuthPassword] = useState("");
  const [authInviteCode, setAuthInviteCode] = useState("");
  const [inviteRequired, setInviteRequired] = useState(false);
  const [authError, setAuthError] = useState("");
  const [authSubmitting, setAuthSubmitting] = useState(false);

  const [chats, setChats] = useState([]);
  const [activeChatId, setActiveChatId] = useState(null);
  const [messages, setMessages] = useState([INITIAL_MESSAGE]);

  const [question, setQuestion] = useState("");
  const [pendingChatIds, setPendingChatIds] = useState(() => new Set());
  const [creatingChat, setCreatingChat] = useState(false);
  const [backendOnline, setBackendOnline] = useState(false);
  const [loadingChats, setLoadingChats] = useState(true);
  const [sidebarOpen, setSidebarOpen] = useState(false);
  const [showScrollToBottom, setShowScrollToBottom] = useState(false);

  const [editingChatId, setEditingChatId] = useState(null);
  const [editingTitle, setEditingTitle] = useState("");
  const [chatSearchQuery, setChatSearchQuery] = useState("");

  const [feedbackGiven, setFeedbackGiven] = useState({});
  const [feedbackPickerFor, setFeedbackPickerFor] = useState(null);
  const [copiedMessageKey, setCopiedMessageKey] = useState(null);
  const [editingMessageIndex, setEditingMessageIndex] = useState(null);
  const [editingMessageText, setEditingMessageText] = useState("");

  // Voice: capability flags from GET /voice/config, push-to-talk state,
  // and which message (by key) is currently being read aloud.
  const [voiceConfig, setVoiceConfig] = useState({ stt_enabled: false, tts_enabled: false });
  const [recordingState, setRecordingState] = useState("idle"); // idle | recording | transcribing | error
  const [recordSeconds, setRecordSeconds] = useState(0);
  const [voiceError, setVoiceError] = useState("");
  const [speakingKey, setSpeakingKey] = useState(null);
  const browserSpeakerRef = useRef(null);
  if (!browserSpeakerRef.current) browserSpeakerRef.current = createBrowserSpeaker();
  const [voiceModeOpen, setVoiceModeOpen] = useState(false);

  // GUC inbox sync (personal mail agent): the header button only appears
  // for accounts the backend has enabled it for (GET /mail/status).
  const [mailAvailable, setMailAvailable] = useState(false);
  const [inboxOpen, setInboxOpen] = useState(false);
  const messagesRef = useRef(messages);

  const chatEndRef = useRef(null);
  const chatScrollRef = useRef(null);
  const chatInnerRef = useRef(null);
  const appRef = useRef(null);
  const heroTitleRef = useRef(null);
  const previousMessagesRef = useRef({ chatId: null, count: 0 });
  const textareaRef = useRef(null);
  const activeChatIdRef = useRef(null);
  const streamControllerRef = useRef(null);
  const recorderRef = useRef(null);
  const ttsPlayerRef = useRef(null);

  const isCurrentChatPending = Boolean(
    activeChatId && pendingChatIds.has(activeChatId)
  );
  const isComposerBusy = creatingChat || isCurrentChatPending;
  const hasStreamingMessage = messages.some((message) => message.streaming);

  const filteredChats = chatSearchQuery.trim()
    ? chats.filter((chat) =>
        (chat.title || chat.name || "")
          .toLowerCase()
          .includes(chatSearchQuery.trim().toLowerCase())
      )
    : chats;

  // Kept in sync synchronously (not via a useEffect) so async callbacks
  // that check "is this still the active chat?" right after switching
  // never read a stale value from a not-yet-committed render.
  function updateActiveChatId(chatId) {
    // Stop any answer being read aloud -- it belongs to the chat we're
    // leaving, not the one we're opening.
    stopSpeaking();
    activeChatIdRef.current = chatId;
    setActiveChatId(chatId);
  }

  useEffect(() => {
    setUnauthorizedHandler(() => {
      storeToken(null);
      setToken(null);
    });
  }, []);

  // Stop audio playback / recording if the app unmounts mid-stream.
  useEffect(() => {
    return () => {
      ttsPlayerRef.current?.stop();
      recorderRef.current?.cancel();
    };
  }, []);

  useEffect(() => {
    messagesRef.current = messages;
  }, [messages]);

  useEffect(() => {
    if (token) {
      initialize();
    } else {
      // Logged out we still need /health, so the sign-up form knows
      // whether this deployment requires an invite code.
      checkBackend();
    }
  }, [token]);

  // Smooth wheel scrolling for the transcript (Lenis on the chat column).
  const lenisRef = useLenis(chatScrollRef, chatInnerRef, Boolean(token));

  function scrollChatToEnd() {
    const lenis = lenisRef.current;

    if (lenis) {
      // lerp (not a fixed duration) so repeated calls while an answer
      // streams in retarget smoothly instead of restarting.
      lenis.scrollTo("bottom", { lerp: 0.14 });
    } else {
      chatEndRef.current?.scrollIntoView({ behavior: "smooth" });
    }
  }

  useEffect(() => {
    if (!showScrollToBottom) {
      scrollChatToEnd();
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [messages, isCurrentChatPending, showScrollToBottom]);

  // One orchestrated entrance when the chat UI first appears: the glass
  // panes settle in, then the empty-state question reveals word by word.
  useGSAP(
    () => {
      if (!token) return undefined;

      const mm = gsap.matchMedia();

      mm.add("(prefers-reduced-motion: no-preference)", () => {
        const timeline = gsap.timeline({ defaults: { ease: "power3.out", duration: 0.8 } });

        timeline
          .from(".header-glass", { y: -18, opacity: 0, clearProps: "transform,opacity" })
          .from(".sidebar", { x: -22, opacity: 0, clearProps: "transform,opacity" }, "-=0.6")
          .from(".composer-glass", { y: 22, opacity: 0, clearProps: "transform,opacity" }, "-=0.6");

        if (heroTitleRef.current) {
          const split = SplitText.create(heroTitleRef.current, { type: "words", mask: "words" });

          timeline.from(
            split.words,
            { yPercent: 110, duration: 0.9, stagger: 0.06, onComplete: () => split.revert() },
            "-=0.55"
          );
        }
      });

      return () => mm.revert();
    },
    { dependencies: [token] }
  );

  // Motion that answers an action: a message glides in only when the
  // conversation grows by one or two in the same chat (sending, or the
  // answer starting). Opening a chat changes activeChatId and clearing
  // shrinks the list, so neither replays an entrance for old messages.
  useGSAP(
    () => {
      const previous = previousMessagesRef.current;
      const count = messages.length;
      const added = count - previous.count;

      previousMessagesRef.current = { chatId: activeChatId, count };

      if (previous.chatId !== activeChatId || added < 1 || added > 2 || prefersReducedMotion()) return;

      const nodes = gsap.utils.toArray(".chat-inner > .message", appRef.current).slice(-added);

      gsap.from(nodes, {
        y: 14,
        opacity: 0,
        scale: 0.985,
        duration: 0.55,
        ease: "power3.out",
        stagger: 0.06,
        clearProps: "transform,opacity",
      });
    },
    { dependencies: [messages.length, activeChatId] }
  );

  useEffect(() => {
    const el = chatScrollRef.current;

    if (!el) return;

    function handleScroll() {
      const distanceFromBottom =
        el.scrollHeight - el.scrollTop - el.clientHeight;

      setShowScrollToBottom(distanceFromBottom > 200);
    }

    el.addEventListener("scroll", handleScroll);

    return () => el.removeEventListener("scroll", handleScroll);
  }, []);

  function scrollToBottom() {
    scrollChatToEnd();
    setShowScrollToBottom(false);
  }

  async function initialize() {
    await checkBackend();
    await loadChats();
    await loadVoiceConfig();
    await loadMailStatus();
  }

  async function loadMailStatus() {
    try {
      const response = await fetchWithTimeout(`${API_URL}/mail/status`);

      if (response.ok) {
        const body = await response.json();
        setMailAvailable(Boolean(body.available));
      }
    } catch {
      // Inbox sync is optional -- no button this session.
    }
  }

  async function loadVoiceConfig() {
    try {
      const response = await fetchWithTimeout(`${API_URL}/voice/config`);

      if (response.ok) {
        setVoiceConfig(await response.json());
      }
    } catch {
      // Voice is optional -- a failed config fetch just means no
      // mic/speaker controls this session.
    }
  }

  // -- Voice input (push-to-talk) -------------------------------------

  async function startRecording() {
    if (recordingState !== "idle") return;

    setVoiceError("");
    stopSpeaking();

    let recorder;

    try {
      recorder = await createRecorder({
        maxSeconds: voiceConfig.max_audio_seconds || 120,
        onTick: setRecordSeconds,
        onAutoStop: () => stopRecording(),
      });
    } catch (error) {
      const reason = error?.message;
      setVoiceError(
        reason === "denied"
          ? "Microphone access was blocked. Allow it in your browser settings to use voice."
          : reason === "nomic"
          ? "No microphone was found."
          : "Voice input isn't available in this browser."
      );
      return;
    }

    recorderRef.current = recorder;
    setRecordSeconds(0);
    setRecordingState("recording");
    recorder.start();
  }

  async function stopRecording() {
    if (recordingState !== "recording" || !recorderRef.current) return;

    setRecordingState("transcribing");

    const blob = await recorderRef.current.stop();
    recorderRef.current = null;

    if (!blob || blob.size === 0) {
      setVoiceError("That recording was empty. Try again.");
      setRecordingState("idle");
      return;
    }

    try {
      const response = await fetchWithTimeout(
        `${API_URL}/voice/stt`,
        { method: "POST", body: blob, headers: { "Content-Type": blob.type || "audio/webm" } },
        30000
      );

      if (!response.ok) {
        throw new Error(`HTTP ${response.status}`);
      }

      const data = await response.json();
      const text = (data.normalized || data.transcript || "").trim();

      if (!text) {
        setVoiceError("Couldn't make out any words. Try again.");
      } else {
        setQuestion((current) => (current.trim() ? `${current.trim()} ${text}` : text));
        setTimeout(() => textareaRef.current?.focus(), 0);
      }
    } catch (error) {
      setVoiceError(
        /HTTP 4\d\d/.test(error.message || "")
          ? "That recording couldn't be transcribed."
          : "Transcription failed. Please try again."
      );
    } finally {
      setRecordingState("idle");
      setRecordSeconds(0);
    }
  }

  // -- Voice output (read an answer aloud) ---------------------------

  function stopSpeaking() {
    ttsPlayerRef.current?.stop();
    ttsPlayerRef.current = null;
    setSpeakingKey(null);
  }

  async function speakMessage(messageKey, text) {
    if (speakingKey === messageKey) {
      stopSpeaking();
      return;
    }

    stopSpeaking();
    setVoiceError("");
    setSpeakingKey(messageKey);

    // The browser's own voice: starts instantly, no server call, no daily
    // TTS quota. Spoken sentence by sentence (some browsers cut off long
    // single utterances). Falls back to server TTS below.
    const speaker = browserSpeakerRef.current;
    if (speaker.isSupported()) {
      const { chunks, remainder } = splitSpeechChunks(text);
      const queue = createPlaybackQueue({
        play: createSpeechPlayer({ speaker }).play,
        onIdle: () => setSpeakingKey((key) => (key === messageKey ? null : key)),
      });
      [...chunks, ...finalChunk(remainder)].forEach((chunk) => queue.enqueue(Promise.resolve(chunk)));
      ttsPlayerRef.current = { stop: () => queue.clear() };
      return;
    }

    try {
      const response = await fetchWithTimeout(
        `${API_URL}/voice/tts`,
        {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ text }),
        },
        30000
      );

      if (!response.ok) {
        throw new Error(`HTTP ${response.status}`);
      }

      const blob = await response.blob();

      // The user may have moved on while the audio was being generated.
      if (activeChatIdRef.current !== activeChatId && activeChatId !== null) {
        setSpeakingKey(null);
        return;
      }

      ttsPlayerRef.current = playAudioBlob(blob, { onEnded: () => setSpeakingKey(null) });
    } catch {
      // TTS failure must never affect the displayed answer.
      setVoiceError("Couldn't play audio for that answer.");
      setSpeakingKey(null);
    }
  }

  async function checkBackend() {
    try {
      const response = await fetchWithTimeout(`${API_URL}/health`);

      setBackendOnline(response.ok);

      if (response.ok) {
        const data = await response.json().catch(() => ({}));
        setInviteRequired(Boolean(data?.invite_required));
      }

      return response.ok;
    } catch {
      setBackendOnline(false);
      return false;
    }
  }

  async function loadChats() {
    setLoadingChats(true);

    try {
      const response = await fetchWithTimeout(`${API_URL}/chats`);

      if (!response.ok) {
        throw new Error(`HTTP ${response.status}`);
      }

      const data = await response.json();

      const loadedChats = Array.isArray(data)
        ? data
        : data.chats || [];

      setChats(loadedChats);

      if (loadedChats.length > 0) {
        await openChat(loadedChats[0].id);
      } else {
        updateActiveChatId(null);
        setMessages([INITIAL_MESSAGE]);
      }

      setBackendOnline(true);
    } catch (error) {
      console.error(error);

      if (isNetworkFailure(error)) {
        setBackendOnline(false);
      }
    } finally {
      setLoadingChats(false);
    }
  }

  async function loadChatsWithoutOpening() {
    try {
      const response = await fetchWithTimeout(`${API_URL}/chats`);

      if (!response.ok) {
        return;
      }

      const data = await response.json();

      const loadedChats = Array.isArray(data)
        ? data
        : data.chats || [];

      setChats(loadedChats);
    } catch (error) {
      console.error(error);
    }
  }

  async function createChat() {
    if (creatingChat) {
      return;
    }

    setCreatingChat(true);

    try {
      const response = await fetchWithTimeout(`${API_URL}/chats`, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
        },
        body: JSON.stringify({
          title: "New Chat",
        }),
      });

      if (!response.ok) {
        throw new Error(`HTTP ${response.status}`);
      }

      const chat = await response.json();

      setChats((previous) => [chat, ...previous]);

      updateActiveChatId(chat.id);
      setMessages([INITIAL_MESSAGE]);
      setQuestion("");

      setEditingChatId(null);
      setEditingTitle("");
      setSidebarOpen(false);

      setBackendOnline(true);
    } catch (error) {
      console.error(error);

      if (isNetworkFailure(error)) {
        setBackendOnline(false);
      }
    } finally {
      setCreatingChat(false);
    }
  }

  async function openChat(chatId) {
    if (!chatId || chatId === activeChatId) {
      setSidebarOpen(false);
      return;
    }

    try {
      const response = await fetchWithTimeout(
        `${API_URL}/chats/${chatId}`
      );

      if (!response.ok) {
        throw new Error(`HTTP ${response.status}`);
      }

      const chat = await response.json();

      updateActiveChatId(chatId);

      const loadedMessages = chat.messages || [];

      if (loadedMessages.length > 0) {
        setMessages(
          loadedMessages.map((message) => ({
            role: message.role,
            content: message.content,
            sources: message.sources || [],
            verification: message.verification || null,
            messageId: message.id,
          }))
        );
      } else {
        setMessages([INITIAL_MESSAGE]);
      }

      setQuestion("");

      setEditingChatId(null);
      setEditingTitle("");
      setSidebarOpen(false);
      setFeedbackPickerFor(null);

      setBackendOnline(true);
    } catch (error) {
      console.error(error);

      setMessages([
        {
          role: "assistant",
          isError: true,
          content: `Couldn't open this chat. ${describeError(error)}`,
        },
      ]);

      if (isNetworkFailure(error)) {
        setBackendOnline(false);
      }
    }
  }

  function stopGenerating() {
    streamControllerRef.current?.abort();
  }

  async function askQuestion(customQuestion = null) {
    const userQuestion = (
      customQuestion ?? question
    ).trim();

    if (!userQuestion) {
      return;
    }

    const requestChatId = activeChatId;

    if (requestChatId && pendingChatIds.has(requestChatId)) {
      return;
    }

    const history = messages
      .filter(
        (message) =>
          message.role === "user" ||
          message.role === "assistant"
      )
      .map((message) => ({
        role: message.role,
        content: message.content,
      }));

    setMessages((previous) => [
      ...previous,
      {
        role: "user",
        content: userQuestion,
      },
    ]);

    setQuestion("");

    // The backend creates the chat if requestChatId is null; until the
    // "start" event tells us the real id, track pending-ness under a
    // temporary key so the composer disables immediately.
    const pendingKey = requestChatId ?? `__pending_new__${Date.now()}`;

    setPendingChatIds((previous) => {
      const next = new Set(previous);
      next.add(pendingKey);
      return next;
    });

    const controller = new AbortController();
    streamControllerRef.current = controller;

    let resolvedChatId = requestChatId;
    const streamId = `stream-${Date.now()}-${Math.random()}`;
    let streamStarted = false;

    function isStillActive() {
      return (
        resolvedChatId &&
        activeChatIdRef.current === resolvedChatId
      );
    }

    try {
      const response = await fetch(`${API_URL}/ask/stream`, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          ...authHeaders(),
        },
        body: JSON.stringify({
          chat_id: requestChatId,
          question: userQuestion,
          history,
        }),
        signal: controller.signal,
      });

      if (response.status === 401 && getStoredToken()) {
        unauthorizedHandler();
      }

      if (!response.ok || !response.body) {
        const error = new Error(`HTTP ${response.status}`);
        // A 429 carries a specific, user-facing reason (per-minute vs
        // daily limit) in our own sanitized error envelope -- show it.
        if (response.status === 429) {
          error.userMessage = await readServerErrorMessage(response);
        }
        throw error;
      }

      setBackendOnline(true);

      const reader = response.body.getReader();
      const decoder = new TextDecoder();
      let buffer = "";

      while (true) {
        const { done, value } = await reader.read();

        if (done) break;

        buffer += decoder.decode(value, { stream: true });

        const chunks = buffer.split("\n\n");
        buffer = chunks.pop();

        for (const rawChunk of chunks) {
          const parsed = parseSseChunk(rawChunk);

          if (!parsed) continue;

          const { event, data } = parsed;

          if (event === "start") {
            resolvedChatId = data.chat_id;

            setPendingChatIds((previous) => {
              const next = new Set(previous);
              next.delete(pendingKey);
              next.add(resolvedChatId);
              return next;
            });

            if (!requestChatId) {
              updateActiveChatId(resolvedChatId);
              setChats((previous) => [
                {
                  id: resolvedChatId,
                  title: userQuestion.slice(0, 50),
                  created_at: new Date().toISOString(),
                  updated_at: new Date().toISOString(),
                },
                ...previous,
              ]);
            }
          } else if (event === "token") {
            if (isStillActive()) {
              if (!streamStarted) {
                streamStarted = true;
                setMessages((previous) => [
                  ...previous,
                  {
                    role: "assistant",
                    content: data.delta,
                    streaming: true,
                    streamId,
                  },
                ]);
              } else {
                setMessages((previous) =>
                  previous.map((message) =>
                    message.streamId === streamId
                      ? { ...message, content: message.content + data.delta }
                      : message
                  )
                );
              }
            }
          } else if (event === "done") {
            if (isStillActive()) {
              setMessages((previous) =>
                previous.map((message) =>
                  message.streamId === streamId
                    ? {
                        role: "assistant",
                        content: data.answer,
                        sources: data.sources || [],
                        verification: data.verification || null,
                        messageId: data.message_id,
                        streamId,
                      }
                    : message
                )
              );
            }

            await loadChatsWithoutOpening();
          }
        }
      }
    } catch (error) {
      console.error(error);

      const wasAborted = error.name === "AbortError";

      if (!wasAborted && isNetworkFailure(error)) {
        setBackendOnline(false);
      }

      if (isStillActive() || (!resolvedChatId && !requestChatId)) {
        if (wasAborted && streamStarted) {
          // Keep whatever was streamed so far instead of discarding it.
          setMessages((previous) =>
            previous.map((message) =>
              message.streamId === streamId
                ? { ...message, streaming: false }
                : message
            )
          );
        } else if (!wasAborted) {
          setMessages((previous) => [
            ...previous,
            {
              role: "assistant",
              isError: true,
              content: describeError(error),
              failedQuestion: userQuestion,
            },
          ]);
        }
      }
    } finally {
      setPendingChatIds((previous) => {
        const next = new Set(previous);
        next.delete(pendingKey);
        if (resolvedChatId) next.delete(resolvedChatId);
        return next;
      });

      streamControllerRef.current = null;

      if (isStillActive()) {
        setTimeout(() => {
          textareaRef.current?.focus();
        }, 50);
      }
    }
  }

  function regenerate(index) {
    const target = messages[index];

    if (!target || target.role !== "assistant") return;

    let questionIndex = index - 1;

    while (questionIndex >= 0 && messages[questionIndex].role !== "user") {
      questionIndex -= 1;
    }

    if (questionIndex < 0) return;

    askQuestion(messages[questionIndex].content);
  }

  function startEditingMessage(index) {
    const target = messages[index];

    if (!target || target.role !== "user") return;

    setEditingMessageIndex(index);
    setEditingMessageText(target.content);
  }

  function cancelEditingMessage() {
    setEditingMessageIndex(null);
    setEditingMessageText("");
  }

  function resendEditedMessage() {
    const text = editingMessageText.trim();

    if (!text) return;

    // Sends the edited text as a new turn rather than replacing the
    // original in place -- same deliberate simplification as
    // regenerate(): true edit-in-place would need the backend to
    // support overwriting/removing prior messages, which is out of
    // scope here. Reloading the chat later will show both.
    setEditingMessageIndex(null);
    setEditingMessageText("");
    askQuestion(text);
  }

  async function copyMessage(content, key) {
    try {
      await navigator.clipboard.writeText(content);
      setCopiedMessageKey(key);
      setTimeout(() => setCopiedMessageKey(null), 1500);
    } catch (error) {
      console.error(error);
    }
  }

  async function sendFeedback(messageId, rating, reason = null, comment = null) {
    if (!activeChatId || !messageId) return;

    try {
      const response = await fetchWithTimeout(`${API_URL}/feedback`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          chat_id: activeChatId,
          message_id: messageId,
          rating,
          reason,
          comment,
        }),
      });

      if (!response.ok) {
        throw new Error(`HTTP ${response.status}`);
      }

      setFeedbackGiven((previous) => ({ ...previous, [messageId]: rating }));
      setFeedbackPickerFor(null);
    } catch (error) {
      console.error(error);
    }
  }

  async function renameChat(chatId) {
    const title = editingTitle.trim();

    if (!title) {
      setEditingChatId(null);
      setEditingTitle("");
      return;
    }

    try {
      const response = await fetchWithTimeout(
        `${API_URL}/chats/${chatId}`,
        {
          method: "PATCH",
          headers: {
            "Content-Type": "application/json",
          },
          body: JSON.stringify({
            title,
          }),
        }
      );

      if (!response.ok) {
        throw new Error(`HTTP ${response.status}`);
      }

      const updatedChat = await response.json();

      setChats((previous) =>
        previous.map((chat) =>
          chat.id === chatId
            ? updatedChat
            : chat
        )
      );

      setEditingChatId(null);
      setEditingTitle("");

      setBackendOnline(true);
    } catch (error) {
      console.error(error);

      if (isNetworkFailure(error)) {
        setBackendOnline(false);
      }
    }
  }

  async function deleteChat(chatId) {
    const confirmed = window.confirm(
      "Are you sure you want to delete this chat?"
    );

    if (!confirmed) {
      return;
    }

    try {
      const response = await fetchWithTimeout(
        `${API_URL}/chats/${chatId}`,
        {
          method: "DELETE",
        }
      );

      if (!response.ok) {
        throw new Error(`HTTP ${response.status}`);
      }

      const remainingChats = chats.filter(
        (chat) => chat.id !== chatId
      );

      setChats(remainingChats);

      setEditingChatId(null);
      setEditingTitle("");

      if (activeChatId === chatId) {
        if (remainingChats.length > 0) {
          await openChat(remainingChats[0].id);
        } else {
          updateActiveChatId(null);
          setMessages([INITIAL_MESSAGE]);
          setQuestion("");
        }
      }

      setBackendOnline(true);
    } catch (error) {
      console.error(error);

      if (isNetworkFailure(error)) {
        setBackendOnline(false);
      }
    }
  }

  function handleKeyDown(event) {
    if (
      event.key === "Enter" &&
      !event.shiftKey
    ) {
      event.preventDefault();
      askQuestion();
    }
  }

  function handleInput(event) {
    setQuestion(event.target.value);

    const textarea = event.target;

    textarea.style.height = "auto";

    textarea.style.height = `${Math.min(
      textarea.scrollHeight,
      160
    )}px`;
  }

  function clearCurrentChat() {
    updateActiveChatId(null);
    setMessages([INITIAL_MESSAGE]);
    setQuestion("");
  }

  function getChatTitle(chat) {
    return (
      chat.title ||
      chat.name ||
      "Untitled Chat"
    );
  }

  async function handleAuthSubmit(event) {
    event.preventDefault();
    setAuthSubmitting(true);
    setAuthError("");

    try {
      const response = await fetchWithTimeout(`${API_URL}/auth/${authMode}`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          email: authEmail.trim(),
          password: authPassword,
          ...(authMode === "register" && authInviteCode.trim()
            ? { invite_code: authInviteCode.trim() }
            : {}),
        }),
      });

      const data = await response.json().catch(() => ({}));

      if (!response.ok) {
        setAuthError(data?.error?.message || "That didn't work. Please check your details and try again.");
        return;
      }

      storeToken(data.access_token);
      setToken(data.access_token);
      setAuthPassword("");
    } catch (error) {
      setAuthError(describeError(error));
    } finally {
      setAuthSubmitting(false);
    }
  }

  function handleLogout() {
    setVoiceModeOpen(false);
    storeToken(null);
    setToken(null);
    setChats([]);
    updateActiveChatId(null);
    setMessages([INITIAL_MESSAGE]);
  }

  // -- Interactive voice mode: turns land in the same messages / chat --

  function voiceUserTurn(text) {
    setMessages((previous) => [...previous, { role: "user", content: text }]);
  }

  function voiceAssistantToken(streamId, full) {
    setMessages((previous) => {
      if (previous.some((m) => m.streamId === streamId)) {
        return previous.map((m) => (m.streamId === streamId ? { ...m, content: full } : m));
      }
      return [...previous, { role: "assistant", content: full, streaming: true, streamId }];
    });
  }

  function voiceAssistantDone(streamId, data) {
    setMessages((previous) =>
      previous.map((m) =>
        m.streamId === streamId
          ? {
              role: "assistant",
              content: data.answer,
              sources: data.sources || [],
              verification: data.verification || null,
              messageId: data.message_id,
            }
          : m
      )
    );
    loadChatsWithoutOpening();
  }

  function voiceAssistantError(streamId, message) {
    setMessages((previous) => {
      const errorMessage = { role: "assistant", isError: true, content: message };
      if (previous.some((m) => m.streamId === streamId)) {
        return previous.map((m) => (m.streamId === streamId ? errorMessage : m));
      }
      return [...previous, errorMessage];
    });
  }

  function voiceChatCreated(chatId, firstQuestion) {
    if (!activeChatIdRef.current) {
      updateActiveChatId(chatId);
      setChats((previous) => [
        {
          id: chatId,
          title: (firstQuestion || "Voice chat").slice(0, 50),
          created_at: new Date().toISOString(),
          updated_at: new Date().toISOString(),
        },
        ...previous,
      ]);
    }
  }

  if (!token) {
    return (
      <div className="auth-screen">
        <LightField busy={authSubmitting} />

        <GlassSurface className="auth-glass" borderRadius={32} backgroundOpacity={0.32} saturation={1.4}>
        <form className="auth-card" onSubmit={handleAuthSubmit}>
          <div className="brand">
            <div className="brand-icon">
              <BrandMark />
            </div>
            <div>
              <h1>GUC Friend</h1>
              <p>Your AI student assistant</p>
            </div>
          </div>

          <h2>{authMode === "login" ? "Log in" : "Create an account"}</h2>

          {authError && <div className="auth-error" role="alert">{authError}</div>}

          <label htmlFor="auth-email">Email</label>
          <input
            id="auth-email"
            type="email"
            required
            autoComplete="email"
            value={authEmail}
            onChange={(event) => setAuthEmail(event.target.value)}
          />

          <label htmlFor="auth-password">Password</label>
          <input
            id="auth-password"
            type="password"
            required
            minLength={authMode === "register" ? 8 : undefined}
            autoComplete={authMode === "login" ? "current-password" : "new-password"}
            value={authPassword}
            onChange={(event) => setAuthPassword(event.target.value)}
          />

          {authMode === "register" && inviteRequired && (
            <>
              <label htmlFor="auth-invite">Invite code</label>
              <input
                id="auth-invite"
                type="text"
                required
                autoComplete="off"
                value={authInviteCode}
                onChange={(event) => setAuthInviteCode(event.target.value)}
              />
            </>
          )}

          <button type="submit" className="auth-submit" disabled={authSubmitting}>
            {authSubmitting ? "Please wait…" : authMode === "login" ? "Log in" : "Sign up"}
          </button>

          <button
            type="button"
            className="auth-switch"
            onClick={() => {
              setAuthMode(authMode === "login" ? "register" : "login");
              setAuthError("");
            }}
          >
            {authMode === "login" ? "Need an account? Sign up" : "Already have an account? Log in"}
          </button>
        </form>
        </GlassSurface>
      </div>
    );
  }

  return (
    <div className="app" ref={appRef}>
      <LightField busy={isCurrentChatPending} />

      <header className="header">
        <GlassSurface className="header-glass" borderRadius={999} backgroundOpacity={0.3} displace={5} saturation={1.5}>
        <div className="header-inner">
          <button
            className="sidebar-toggle"
            onClick={() => setSidebarOpen((open) => !open)}
            aria-label={sidebarOpen ? "Close chat list" : "Open chat list"}
            aria-expanded={sidebarOpen}
          >
            <span />
            <span />
            <span />
          </button>

          <div className="brand">
            <div className="brand-icon">
              <BrandMark />
            </div>

            <div>
              <h1>GUC Friend</h1>

              <p>
                Your AI student assistant
              </p>
            </div>
          </div>

          <div className="header-actions">
            <div
              className={`status ${
                backendOnline
                  ? "online"
                  : "offline"
              }`}
            >
              <span className="status-dot" />

              <span className="status-label">
                {backendOnline
                  ? "Online"
                  : "Offline"}
              </span>
            </div>

            {voiceConfig.stt_enabled && voiceConfig.tts_enabled && isRecordingSupported() && (
              <button
                className="clear-button voice-mode-button"
                onClick={() => setVoiceModeOpen(true)}
                aria-label="Start a voice conversation"
              >
                🎙 Voice
              </button>
            )}

            {mailAvailable && (
              <button
                className="clear-button"
                onClick={() => setInboxOpen(true)}
                aria-label="Open GUC inbox"
              >
                Inbox
              </button>
            )}

            <button
              className="clear-button"
              onClick={clearCurrentChat}
              disabled={messages.length <= 1 && !activeChatId}
            >
              New chat
            </button>

            <button
              className="clear-button"
              onClick={handleLogout}
              aria-label="Log out"
            >
              Log out
            </button>
          </div>
        </div>
        </GlassSurface>
      </header>

      {voiceModeOpen && (
        <VoiceMode
          apiUrl={API_URL}
          authHeader={authHeaders()}
          voiceConfig={voiceConfig}
          activeChatId={activeChatId}
          getHistory={() =>
            (messagesRef.current || [])
              .filter((m) => m.role === "user" || m.role === "assistant")
              .map((m) => ({ role: m.role, content: m.content }))
          }
          onUserTurn={voiceUserTurn}
          onAssistantToken={voiceAssistantToken}
          onAssistantDone={voiceAssistantDone}
          onAssistantError={voiceAssistantError}
          onChatCreated={voiceChatCreated}
          onClose={() => setVoiceModeOpen(false)}
        />
      )}

      {inboxOpen && (
        <InboxPanel
          request={(path, options) => fetchWithTimeout(`${API_URL}${path}`, options)}
          onClose={() => setInboxOpen(false)}
        />
      )}

      <div className="layout">
        {sidebarOpen && (
          <div
            className="sidebar-backdrop"
            onClick={() => setSidebarOpen(false)}
          />
        )}

        <aside className={`sidebar ${sidebarOpen ? "open" : ""}`}>
          <div className="sidebar-header">
            <h2>Chats</h2>

            <button
              className="new-chat-button"
              onClick={createChat}
              disabled={creatingChat}
            >
              + New Chat
            </button>

            {chats.length > 0 && (
              <input
                className="chat-search-input"
                type="search"
                placeholder="Search chats..."
                value={chatSearchQuery}
                onChange={(event) => setChatSearchQuery(event.target.value)}
                aria-label="Search chats"
              />
            )}
          </div>

          <div className="chat-list">
            {loadingChats ? (
              <div className="sidebar-empty">
                Loading chats...
              </div>
            ) : chats.length === 0 ? (
              <div className="sidebar-empty">
                No chats yet.
                <br />
                Start a new conversation.
              </div>
            ) : filteredChats.length === 0 ? (
              <div className="sidebar-empty">
                No chats match "{chatSearchQuery}".
              </div>
            ) : (
              filteredChats.map((chat) => {
                const chatIsPending = pendingChatIds.has(chat.id);

                return (
                  <div
                    key={chat.id}
                    className={`chat-item-wrapper ${
                      activeChatId === chat.id
                        ? "active"
                        : ""
                    }`}
                  >
                    {editingChatId === chat.id ? (
                      <input
                        className="chat-title-input"
                        value={editingTitle}
                        autoFocus
                        onChange={(event) =>
                          setEditingTitle(
                            event.target.value
                          )
                        }
                        onKeyDown={(event) => {
                          if (
                            event.key === "Enter"
                          ) {
                            event.preventDefault();
                            renameChat(chat.id);
                          }

                          if (
                            event.key === "Escape"
                          ) {
                            setEditingChatId(null);
                            setEditingTitle("");
                          }
                        }}
                        onBlur={() =>
                          renameChat(chat.id)
                        }
                      />
                    ) : (
                      <>
                        <button
                          className="chat-item"
                          onClick={() =>
                            openChat(chat.id)
                          }
                          aria-current={
                            activeChatId === chat.id
                              ? "true"
                              : undefined
                          }
                        >
                          <span className="chat-item-title">
                            {getChatTitle(chat)}
                          </span>

                          {chatIsPending && (
                            <span
                              className="chat-item-pending"
                              aria-label="Generating a response"
                              title="Generating a response"
                            />
                          )}
                        </button>

                        <div className="chat-actions">
                          <button
                            className="chat-action-button"
                            onClick={() => {
                              setEditingChatId(
                                chat.id
                              );
                              setEditingTitle(
                                getChatTitle(chat)
                              );
                            }}
                            disabled={chatIsPending}
                            aria-label={`Rename "${getChatTitle(chat)}"`}
                            title="Rename"
                          >
                            ✎
                          </button>

                          <button
                            className="chat-action-button delete"
                            onClick={() =>
                              deleteChat(chat.id)
                            }
                            disabled={chatIsPending}
                            aria-label={`Delete "${getChatTitle(chat)}"`}
                            title="Delete"
                          >
                            <CloseIcon />
                          </button>
                        </div>
                      </>
                    )}
                  </div>
                );
              })
            )}
          </div>
        </aside>

        <main className="chat" ref={chatScrollRef}>
          <div
            className="chat-inner"
            aria-live="polite"
            ref={chatInnerRef}
          >
            {messages.length === 1 && !activeChatId && (
              <div className="empty-hero">
                <h2 className="empty-hero-title" ref={heroTitleRef}>
                  What do you need to know about GUC?
                </h2>
                <p className="empty-hero-subtitle">
                  Ask about a course, a regulation, a deadline or campus
                  life. Answers come from GUC's own documents.
                </p>

                <div className="empty-hero-chips" aria-hidden="true">
                  {EMPTY_STATE_CATEGORIES.map((category) => (
                    <span key={category} className="empty-hero-chip">
                      {category}
                    </span>
                  ))}
                </div>
              </div>
            )}

            {messages.map(
              (message, index) => {
                const messageKey = message.messageId ?? index;
                const badge = verificationLabel(message.verification);
                const isAssistantDone =
                  message.role === "assistant" &&
                  !message.isError &&
                  !message.streaming &&
                  index !== 0;

                const isEditingThisMessage =
                  message.role === "user" && editingMessageIndex === index;

                const isHeroGreeting =
                  index === 0 && messages.length === 1 && !activeChatId;

                return (
                  <div
                    key={index}
                    className={`message ${message.role}`}
                  >
                    <div className="message-content">
                      {isEditingThisMessage ? (
                        <div className="edit-message-box">
                          <textarea
                            className="edit-message-textarea"
                            value={editingMessageText}
                            onChange={(event) => setEditingMessageText(event.target.value)}
                            onKeyDown={(event) => {
                              if (event.key === "Enter" && !event.shiftKey) {
                                event.preventDefault();
                                resendEditedMessage();
                              }

                              if (event.key === "Escape") {
                                cancelEditingMessage();
                              }
                            }}
                            autoFocus
                            rows={2}
                          />
                          <div className="edit-message-actions">
                            <button
                              className="message-action"
                              onClick={cancelEditingMessage}
                            >
                              Cancel
                            </button>
                            <button
                              className="message-action edit-message-send"
                              onClick={resendEditedMessage}
                              disabled={!editingMessageText.trim()}
                            >
                              Send
                            </button>
                          </div>
                        </div>
                      ) : (
                        <div
                          className={`bubble ${
                            message.isError ? "error" : ""
                          } ${isHeroGreeting ? "hero-greeting" : ""}`}
                        >
                          {message.role === "assistant" ? (
                            <ReactMarkdown remarkPlugins={[remarkGfm]}>
                              {message.content}
                            </ReactMarkdown>
                          ) : (
                            message.content
                          )}
                        </div>
                      )}

                      {message.role === "user" &&
                        !isEditingThisMessage &&
                        !isComposerBusy && (
                          <div className="message-toolbar user-toolbar">
                            <button
                              className="message-action"
                              onClick={() => startEditingMessage(index)}
                              title="Edit and resend"
                            >
                              ✎ Edit
                            </button>
                          </div>
                        )}

                      {badge && (
                        <div className="verification-badge">
                          ⚠ {badge}
                        </div>
                      )}

                      {message.isError && message.failedQuestion && (
                        <button
                          className="message-action retry-button"
                          onClick={() => askQuestion(message.failedQuestion)}
                        >
                          <RefreshIcon /> Retry
                        </button>
                      )}

                      {isAssistantDone && (
                        <div className="message-toolbar">
                          <button
                            className="message-action"
                            onClick={() => copyMessage(message.content, messageKey)}
                            title="Copy answer"
                          >
                            <CopyIcon /> {copiedMessageKey === messageKey ? "Copied" : "Copy"}
                          </button>

                          <button
                            className="message-action"
                            onClick={() => regenerate(index)}
                            title="Regenerate"
                          >
                            <RefreshIcon /> Regenerate
                          </button>

                          {voiceConfig.tts_enabled && (
                            <button
                              className="message-action speak-button"
                              onClick={() => speakMessage(messageKey, message.content)}
                              aria-label={speakingKey === messageKey ? "Stop reading aloud" : "Read answer aloud"}
                              title={speakingKey === messageKey ? "Stop" : "Read aloud"}
                            >
                              {speakingKey === messageKey ? "⏹ Stop" : "🔊 Listen"}
                            </button>
                          )}

                          {message.messageId && (
                            <div className="feedback-group">
                              <button
                                className={`message-action feedback-button ${
                                  feedbackGiven[message.messageId] === "up" ? "active" : ""
                                }`}
                                onClick={() => sendFeedback(message.messageId, "up")}
                                aria-label="Helpful"
                                title="Helpful"
                              >
                                👍
                              </button>

                              <button
                                className={`message-action feedback-button ${
                                  feedbackGiven[message.messageId] === "down" ? "active" : ""
                                }`}
                                onClick={() =>
                                  setFeedbackPickerFor(
                                    feedbackPickerFor === message.messageId
                                      ? null
                                      : message.messageId
                                  )
                                }
                                aria-label="Not helpful"
                                title="Not helpful"
                              >
                                👎
                              </button>
                            </div>
                          )}
                        </div>
                      )}

                      {feedbackPickerFor === message.messageId && (
                        <div className="feedback-picker">
                          {FEEDBACK_REASONS.map((reason) => (
                            <button
                              key={reason}
                              className="feedback-reason"
                              onClick={() =>
                                sendFeedback(message.messageId, "down", reason)
                              }
                            >
                              {reason}
                            </button>
                          ))}
                        </div>
                      )}

                      {feedbackGiven[message.messageId] && (
                        <div className="feedback-thanks">
                          Thanks for the feedback
                        </div>
                      )}
                    </div>
                  </div>
                );
              }
            )}

            {isCurrentChatPending && !hasStreamingMessage && (
              <div className="message assistant">
                <div className="message-content">
                  <div className="bubble thinking">
                    <span />
                    <span />
                    <span />
                  </div>
                </div>
              </div>
            )}

            <div ref={chatEndRef} />
          </div>

          {showScrollToBottom && (
            <button
              className="scroll-to-bottom"
              onClick={scrollToBottom}
              aria-label="Scroll to latest message"
            >
              ↓
            </button>
          )}
        </main>
      </div>

      <div className="input-area">
        {voiceError && (
          <p className="voice-error" role="alert">
            {voiceError}
          </p>
        )}

        <GlassSurface className="composer-glass" borderRadius={30} backgroundOpacity={0.42} displace={7} saturation={1.5}>
        <div className="input-container">
          {voiceConfig.stt_enabled && isRecordingSupported() && (
            recordingState === "recording" ? (
              <button
                type="button"
                className="mic-button recording"
                onClick={stopRecording}
                aria-label="Stop recording"
                title="Stop recording"
              >
                <span className="recording-dot" />
                {formatSeconds(recordSeconds)}
              </button>
            ) : (
              <button
                type="button"
                className="mic-button"
                onClick={startRecording}
                disabled={isComposerBusy || recordingState === "transcribing"}
                aria-label={recordingState === "transcribing" ? "Transcribing" : "Record a voice question"}
                title={recordingState === "transcribing" ? "Transcribing…" : "Record a voice question"}
              >
                {recordingState === "transcribing" ? "…" : "🎤"}
              </button>
            )
          )}

          <textarea
            ref={textareaRef}
            value={question}
            onChange={handleInput}
            onKeyDown={handleKeyDown}
            placeholder={recordingState === "recording" ? "Listening…" : "Ask GUC Friend..."}
            rows={1}
            disabled={isComposerBusy}
            aria-label="Ask GUC Friend a question"
          />

          {isCurrentChatPending ? (
            <button
              className="send-button stop-button"
              onClick={stopGenerating}
              aria-label="Stop generating"
              title="Stop generating"
            >
              <StopIcon />
            </button>
          ) : (
            <button
              className="send-button"
              onClick={() => askQuestion()}
              disabled={
                isComposerBusy ||
                !question.trim()
              }
              aria-label="Send message"
            >
              <SendIcon />
            </button>
          )}
        </div>
        </GlassSurface>

        <p className="input-hint">
          Enter sends. Shift + Enter starts a new line.
        </p>
      </div>
    </div>
  );
}

export default App;
