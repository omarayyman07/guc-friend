import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { render, screen, waitFor, fireEvent, cleanup } from "@testing-library/react";
import App from "./App";

// Phase 7 added an auth gate: App() renders a login screen instead of
// the chat UI when no token is stored. These tests exercise the
// existing authenticated chat behavior, not the login flow itself, so
// a fake token is seeded before every test -- mockFetchRouter below
// matches requests by method/url only, so the Authorization header
// this causes fetchWithTimeout to attach is transparent to them.
beforeEach(() => {
  localStorage.setItem("guc_friend_token", "test-token");
});

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
  localStorage.clear();
});

function jsonResponse(body, ok = true, status = ok ? 200 : 500) {
  return {
    ok,
    status,
    json: async () => body,
  };
}

// Builds a fetch Response-shaped mock whose body is a ReadableStream
// emitting the given SSE events one at a time, mirroring the real
// `event: X\ndata: {...}\n\n` wire format the backend sends.
function sseResponse(events) {
  const encoder = new TextEncoder();
  let index = 0;

  return {
    ok: true,
    status: 200,
    body: {
      getReader: () => ({
        async read() {
          if (index >= events.length) {
            return { done: true, value: undefined };
          }

          const [event, data] = events[index++];
          const text = `event: ${event}\ndata: ${JSON.stringify(data)}\n\n`;

          return { done: false, value: encoder.encode(text) };
        },
      }),
    },
  };
}

// Same shape, but events are pushed in manually and the stream never
// completes until finish() is called -- used to test the "still
// generating" window (e.g. switching chats mid-stream).
function pausableSseResponse() {
  const encoder = new TextEncoder();
  const queue = [];
  let resolveNext = null;
  let finished = false;

  function push(event, data) {
    const value = encoder.encode(`event: ${event}\ndata: ${JSON.stringify(data)}\n\n`);

    if (resolveNext) {
      resolveNext({ done: false, value });
      resolveNext = null;
    } else {
      queue.push({ done: false, value });
    }
  }

  function finish() {
    finished = true;

    if (resolveNext) {
      resolveNext({ done: true, value: undefined });
      resolveNext = null;
    }
  }

  const response = {
    ok: true,
    status: 200,
    body: {
      getReader: () => ({
        read() {
          if (queue.length > 0) {
            return Promise.resolve(queue.shift());
          }

          if (finished) {
            return Promise.resolve({ done: true, value: undefined });
          }

          return new Promise((resolve) => {
            resolveNext = resolve;
          });
        },
      }),
    },
  };

  return { response, push, finish };
}

function mockFetchRouter(handlers) {
  return vi.fn(async (url, options = {}) => {
    const method = options.method || "GET";

    for (const handler of handlers) {
      if (handler.method === method && handler.match(url)) {
        return handler.respond(url, options);
      }
    }

    throw new Error(`Unhandled request in test: ${method} ${url}`);
  });
}

describe("App auth gate", () => {
  it("shows the login screen instead of the chat UI when there is no stored token", async () => {
    localStorage.clear();
    global.fetch = mockFetchRouter([]);

    render(<App />);

    expect(await screen.findByLabelText("Email")).toBeInTheDocument();
    expect(screen.queryByText(/Hi! I'm GUC Friend/)).not.toBeInTheDocument();
  });

  it("logging in stores the token and reveals the chat UI", async () => {
    localStorage.clear();

    global.fetch = mockFetchRouter([
      {
        method: "POST",
        match: (url) => url.endsWith("/auth/login"),
        respond: () =>
          jsonResponse({
            access_token: "new-token",
            token_type: "bearer",
            user: { id: "u1", email: "a@b.com", role: "user", created_at: "t" },
          }),
      },
      { method: "GET", match: (url) => url.endsWith("/health"), respond: () => jsonResponse({ status: "healthy" }) },
      { method: "GET", match: (url) => url.endsWith("/chats"), respond: () => jsonResponse({ chats: [] }) },
    ]);

    render(<App />);

    fireEvent.change(await screen.findByLabelText("Email"), { target: { value: "a@b.com" } });
    fireEvent.change(screen.getByLabelText("Password"), { target: { value: "correct-horse-battery" } });
    fireEvent.click(screen.getByRole("button", { name: "Log in" }));

    expect(await screen.findByText(/Hi! I'm GUC Friend/)).toBeInTheDocument();
    expect(localStorage.getItem("guc_friend_token")).toBe("new-token");
  });
});

describe("App", () => {
  it("renders the greeting and shows the backend as online with no chats", async () => {
    global.fetch = mockFetchRouter([
      { method: "GET", match: (url) => url.endsWith("/health"), respond: () => jsonResponse({ status: "healthy" }) },
      { method: "GET", match: (url) => url.endsWith("/chats"), respond: () => jsonResponse({ chats: [] }) },
    ]);

    render(<App />);

    expect(await screen.findByText(/Hi! I'm GUC Friend/)).toBeInTheDocument();
    expect(await screen.findByText("Online")).toBeInTheDocument();
  });

  it("toggles the mobile sidebar drawer open and closed", async () => {
    global.fetch = mockFetchRouter([
      { method: "GET", match: (url) => url.endsWith("/health"), respond: () => jsonResponse({ status: "healthy" }) },
      { method: "GET", match: (url) => url.endsWith("/chats"), respond: () => jsonResponse({ chats: [] }) },
    ]);

    render(<App />);

    await screen.findByText(/Hi! I'm GUC Friend/);

    const toggle = screen.getByRole("button", { name: "Open chat list" });
    expect(document.querySelector(".sidebar-backdrop")).not.toBeInTheDocument();

    fireEvent.click(toggle);

    expect(document.querySelector(".sidebar.open")).toBeInTheDocument();
    expect(document.querySelector(".sidebar-backdrop")).toBeInTheDocument();

    fireEvent.click(document.querySelector(".sidebar-backdrop"));

    expect(document.querySelector(".sidebar.open")).not.toBeInTheDocument();
  });

  it("shows offline status when the backend health check fails", async () => {
    global.fetch = mockFetchRouter([
      {
        method: "GET",
        match: (url) => url.endsWith("/health"),
        respond: () => {
          throw new TypeError("network error");
        },
      },
    ]);

    render(<App />);

    expect(await screen.findByText("Offline")).toBeInTheDocument();
  });

  it("creates a new chat when the new chat button is clicked", async () => {
    const newChat = { id: "chat-1", title: "New Chat", created_at: "t", updated_at: "t" };

    global.fetch = mockFetchRouter([
      { method: "GET", match: (url) => url.endsWith("/health"), respond: () => jsonResponse({ status: "healthy" }) },
      { method: "GET", match: (url) => url.endsWith("/chats"), respond: () => jsonResponse({ chats: [] }) },
      { method: "POST", match: (url) => url.endsWith("/chats"), respond: () => jsonResponse(newChat) },
    ]);

    render(<App />);

    await screen.findByText(/Hi! I'm GUC Friend/);

    fireEvent.click(screen.getByRole("button", { name: "+ New Chat" }));

    expect(await screen.findByText("New Chat")).toBeInTheDocument();
  });

  it("switches between chats and loads each one's own messages", async () => {
    const chatA = { id: "a", title: "Chat A", created_at: "t", updated_at: "t" };
    const chatB = { id: "b", title: "Chat B", created_at: "t", updated_at: "t" };

    global.fetch = mockFetchRouter([
      { method: "GET", match: (url) => url.endsWith("/health"), respond: () => jsonResponse({ status: "healthy" }) },
      { method: "GET", match: (url) => url.endsWith("/chats"), respond: () => jsonResponse({ chats: [chatA, chatB] }) },
      {
        method: "GET",
        match: (url) => url.endsWith("/chats/a"),
        respond: () => jsonResponse({ ...chatA, messages: [{ id: 1, role: "user", content: "Hello from A" }] }),
      },
      {
        method: "GET",
        match: (url) => url.endsWith("/chats/b"),
        respond: () => jsonResponse({ ...chatB, messages: [{ id: 2, role: "user", content: "Hello from B" }] }),
      },
    ]);

    render(<App />);

    expect(await screen.findByText("Hello from A")).toBeInTheDocument();

    fireEvent.click(screen.getByText("Chat B"));

    expect(await screen.findByText("Hello from B")).toBeInTheDocument();
    expect(screen.queryByText("Hello from A")).not.toBeInTheDocument();
  });

  it("sends a question and streams the answer without displaying its sources", async () => {
    global.fetch = mockFetchRouter([
      { method: "GET", match: (url) => url.endsWith("/health"), respond: () => jsonResponse({ status: "healthy" }) },
      { method: "GET", match: (url) => url.endsWith("/chats"), respond: () => jsonResponse({ chats: [] }) },
      {
        method: "POST",
        match: (url) => url.endsWith("/ask/stream"),
        respond: () =>
          sseResponse([
            ["start", { chat_id: "new-chat" }],
            ["token", { delta: "Math 301 covers " }],
            ["token", { delta: "calculus and differential equations." }],
            [
              "done",
              {
                chat_id: "new-chat",
                message_id: 1,
                answer: "Math 301 covers calculus and differential equations.",
                sources: [{ document: "MATH301_Winter2025", page: 1 }],
                verification: { status: "SUPPORTED", overlap: 0.9 },
              },
            ],
          ]),
      },
    ]);

    render(<App />);

    const textarea = await screen.findByPlaceholderText("Ask GUC Friend...");

    fireEvent.change(textarea, { target: { value: "What are we taking in Math 301?" } });
    fireEvent.keyDown(textarea, { key: "Enter" });

    expect(
      await screen.findByText("Math 301 covers calculus and differential equations.")
    ).toBeInTheDocument();
    expect(screen.queryByText(/MATH301_Winter2025/)).not.toBeInTheDocument();
  });

  it("shows no verification warning on a general-knowledge answer", async () => {
    const done = (status) => ({
      chat_id: "new-chat",
      message_id: 1,
      answer: "Recursion is a function calling itself.",
      sources: [],
      verification: { status, overlap: 0 },
    });
    global.fetch = mockFetchRouter([
      { method: "GET", match: (url) => url.endsWith("/health"), respond: () => jsonResponse({ status: "healthy" }) },
      { method: "GET", match: (url) => url.endsWith("/chats"), respond: () => jsonResponse({ chats: [] }) },
      {
        method: "POST",
        match: (url) => url.endsWith("/ask/stream"),
        respond: () =>
          sseResponse([
            ["start", { chat_id: "new-chat" }],
            ["token", { delta: "Recursion is a function calling itself." }],
            ["done", done("GENERAL")],
          ]),
      },
    ]);

    render(<App />);
    const textarea = await screen.findByPlaceholderText("Ask GUC Friend...");
    fireEvent.change(textarea, { target: { value: "Explain recursion" } });
    fireEvent.keyDown(textarea, { key: "Enter" });

    expect(await screen.findByText("Recursion is a function calling itself.")).toBeInTheDocument();
    expect(screen.queryByText(/could not be fully verified/i)).not.toBeInTheDocument();
  });

  it("hides the GUC inbox button when inbox sync isn't available", async () => {
    global.fetch = mockFetchRouter([
      { method: "GET", match: (url) => url.endsWith("/health"), respond: () => jsonResponse({ status: "healthy" }) },
      { method: "GET", match: (url) => url.endsWith("/chats"), respond: () => jsonResponse({ chats: [] }) },
      { method: "GET", match: (url) => url.endsWith("/mail/status"), respond: () => jsonResponse({ available: false }) },
    ]);

    render(<App />);

    await screen.findByPlaceholderText("Ask GUC Friend...");
    await waitFor(() =>
      expect(global.fetch).toHaveBeenCalledWith(expect.stringMatching(/\/mail\/status$/), expect.anything())
    );
    expect(screen.queryByRole("button", { name: /GUC inbox/ })).not.toBeInTheDocument();
  });

  it("opens the GUC inbox panel when inbox sync is available", async () => {
    const status = {
      available: true, token_active: false, token_created_at: null, token_last_used_at: null,
      message_count: 0, last_ingest_at: null,
    };
    global.fetch = mockFetchRouter([
      { method: "GET", match: (url) => url.endsWith("/health"), respond: () => jsonResponse({ status: "healthy" }) },
      { method: "GET", match: (url) => url.endsWith("/chats"), respond: () => jsonResponse({ chats: [] }) },
      { method: "GET", match: (url) => url.endsWith("/mail/status"), respond: () => jsonResponse(status) },
    ]);

    render(<App />);

    fireEvent.click(await screen.findByRole("button", { name: "Open GUC inbox" }));

    expect(await screen.findByRole("dialog", { name: "GUC inbox" })).toBeInTheDocument();
    expect(await screen.findByRole("button", { name: "Create agent token" })).toBeInTheDocument();
  });

  it("shows the server's daily-limit message when a question is refused with 429", async () => {
    const limitMessage =
      "You've reached the limit of 30 questions in 24 hours. Please try again later. Your chats are saved.";

    global.fetch = mockFetchRouter([
      { method: "GET", match: (url) => url.endsWith("/health"), respond: () => jsonResponse({ status: "healthy" }) },
      { method: "GET", match: (url) => url.endsWith("/chats"), respond: () => jsonResponse({ chats: [] }) },
      {
        method: "POST",
        match: (url) => url.endsWith("/ask/stream"),
        respond: () =>
          jsonResponse({ error: { code: 429, message: limitMessage, request_id: "r1" } }, false, 429),
      },
    ]);

    render(<App />);

    const textarea = await screen.findByPlaceholderText("Ask GUC Friend...");

    fireEvent.change(textarea, { target: { value: "What are we taking in Math 301?" } });
    fireEvent.keyDown(textarea, { key: "Enter" });

    expect(await screen.findByText(limitMessage)).toBeInTheDocument();
    expect(screen.queryByText(/HTTP 429/)).not.toBeInTheDocument();
  });

  it("renders markdown formatting in the streamed answer", async () => {
    global.fetch = mockFetchRouter([
      { method: "GET", match: (url) => url.endsWith("/health"), respond: () => jsonResponse({ status: "healthy" }) },
      { method: "GET", match: (url) => url.endsWith("/chats"), respond: () => jsonResponse({ chats: [] }) },
      {
        method: "POST",
        match: (url) => url.endsWith("/ask/stream"),
        respond: () =>
          sseResponse([
            ["start", { chat_id: "new-chat" }],
            ["token", { delta: "**Bold term** and a list:\n- one\n- two" }],
            [
              "done",
              {
                chat_id: "new-chat",
                message_id: 5,
                answer: "**Bold term** and a list:\n- one\n- two",
                sources: [],
                verification: { status: "SUPPORTED", overlap: 1 },
              },
            ],
          ]),
      },
    ]);

    render(<App />);

    const textarea = await screen.findByPlaceholderText("Ask GUC Friend...");
    fireEvent.change(textarea, { target: { value: "test markdown" } });
    fireEvent.keyDown(textarea, { key: "Enter" });

    await screen.findByText("one");

    const assistantBubbles = document.querySelectorAll(".message.assistant .bubble");
    const lastBubble = assistantBubbles[assistantBubbles.length - 1];

    expect(lastBubble.querySelector("strong")).not.toBeNull();
    expect(lastBubble.querySelector("ul")).not.toBeNull();
  });

  it("copies the answer to the clipboard", async () => {
    const writeText = vi.fn(() => Promise.resolve());
    Object.assign(navigator, { clipboard: { writeText } });

    global.fetch = mockFetchRouter([
      { method: "GET", match: (url) => url.endsWith("/health"), respond: () => jsonResponse({ status: "healthy" }) },
      { method: "GET", match: (url) => url.endsWith("/chats"), respond: () => jsonResponse({ chats: [] }) },
      {
        method: "POST",
        match: (url) => url.endsWith("/ask/stream"),
        respond: () =>
          sseResponse([
            ["start", { chat_id: "new-chat" }],
            ["token", { delta: "The answer." }],
            [
              "done",
              {
                chat_id: "new-chat",
                message_id: 7,
                answer: "The answer.",
                sources: [],
                verification: { status: "SUPPORTED", overlap: 1 },
              },
            ],
          ]),
      },
    ]);

    render(<App />);

    const textarea = await screen.findByPlaceholderText("Ask GUC Friend...");
    fireEvent.change(textarea, { target: { value: "test copy" } });
    fireEvent.keyDown(textarea, { key: "Enter" });

    await screen.findByText("The answer.");

    fireEvent.click(screen.getByTitle("Copy answer"));

    await waitFor(() => expect(writeText).toHaveBeenCalledWith("The answer."));
  });

  it("submits negative feedback with a reason", async () => {
    let feedbackBody = null;

    global.fetch = mockFetchRouter([
      { method: "GET", match: (url) => url.endsWith("/health"), respond: () => jsonResponse({ status: "healthy" }) },
      { method: "GET", match: (url) => url.endsWith("/chats"), respond: () => jsonResponse({ chats: [] }) },
      {
        method: "POST",
        match: (url) => url.endsWith("/ask/stream"),
        respond: () =>
          sseResponse([
            ["start", { chat_id: "new-chat" }],
            ["token", { delta: "The answer." }],
            [
              "done",
              {
                chat_id: "new-chat",
                message_id: 9,
                answer: "The answer.",
                sources: [],
                verification: { status: "SUPPORTED", overlap: 1 },
              },
            ],
          ]),
      },
      {
        method: "POST",
        match: (url) => url.endsWith("/feedback"),
        respond: (_url, options) => {
          feedbackBody = JSON.parse(options.body);
          return jsonResponse({ id: 1, ...feedbackBody });
        },
      },
    ]);

    render(<App />);

    const textarea = await screen.findByPlaceholderText("Ask GUC Friend...");
    fireEvent.change(textarea, { target: { value: "test feedback" } });
    fireEvent.keyDown(textarea, { key: "Enter" });

    await screen.findByText("The answer.");

    fireEvent.click(screen.getByLabelText("Not helpful"));
    fireEvent.click(await screen.findByText("Wrong source"));

    await screen.findByText("Thanks for the feedback");

    expect(feedbackBody).toEqual({
      chat_id: "new-chat",
      message_id: 9,
      rating: "down",
      reason: "Wrong source",
      comment: null,
    });
  });

  it("shows a distinct error message when the ask request fails", async () => {
    global.fetch = mockFetchRouter([
      { method: "GET", match: (url) => url.endsWith("/health"), respond: () => jsonResponse({ status: "healthy" }) },
      { method: "GET", match: (url) => url.endsWith("/chats"), respond: () => jsonResponse({ chats: [] }) },
      {
        method: "POST",
        match: (url) => url.endsWith("/ask/stream"),
        respond: () => jsonResponse({}, false, 500),
      },
    ]);

    render(<App />);

    const textarea = await screen.findByPlaceholderText("Ask GUC Friend...");

    fireEvent.change(textarea, { target: { value: "Will this fail?" } });
    fireEvent.keyDown(textarea, { key: "Enter" });

    expect(
      await screen.findByText(/server ran into a problem/i)
    ).toBeInTheDocument();
  });

  it("does not freeze the composer for a chat that isn't pending", async () => {
    const chatA = { id: "a", title: "Chat A", created_at: "t", updated_at: "t" };
    const chatB = { id: "b", title: "Chat B", created_at: "t", updated_at: "t" };
    const stream = pausableSseResponse();

    global.fetch = mockFetchRouter([
      { method: "GET", match: (url) => url.endsWith("/health"), respond: () => jsonResponse({ status: "healthy" }) },
      { method: "GET", match: (url) => url.endsWith("/chats"), respond: () => jsonResponse({ chats: [chatA, chatB] }) },
      {
        method: "GET",
        match: (url) => url.endsWith("/chats/a"),
        respond: () => jsonResponse({ ...chatA, messages: [] }),
      },
      {
        method: "GET",
        match: (url) => url.endsWith("/chats/b"),
        respond: () => jsonResponse({ ...chatB, messages: [] }),
      },
      {
        method: "POST",
        match: (url) => url.endsWith("/ask/stream"),
        respond: () => stream.response,
      },
    ]);

    render(<App />);
    await screen.findByPlaceholderText("Ask GUC Friend...");

    const textarea = screen.getByPlaceholderText("Ask GUC Friend...");
    fireEvent.change(textarea, { target: { value: "slow question" } });
    fireEvent.keyDown(textarea, { key: "Enter" });

    stream.push("start", { chat_id: "a" });

    await waitFor(() => expect(textarea).toBeDisabled());

    fireEvent.click(screen.getByText("Chat B"));

    await waitFor(() => expect(textarea).not.toBeDisabled());

    stream.finish();
  });

  it("filters the chat list by search query", async () => {
    const chatA = { id: "a", title: "Math 301 questions", created_at: "t", updated_at: "t" };
    const chatB = { id: "b", title: "Remarking regulations", created_at: "t", updated_at: "t" };

    global.fetch = mockFetchRouter([
      { method: "GET", match: (url) => url.endsWith("/health"), respond: () => jsonResponse({ status: "healthy" }) },
      { method: "GET", match: (url) => url.endsWith("/chats"), respond: () => jsonResponse({ chats: [chatA, chatB] }) },
      {
        method: "GET",
        match: (url) => url.endsWith("/chats/a"),
        respond: () => jsonResponse({ ...chatA, messages: [] }),
      },
    ]);

    render(<App />);

    await screen.findByText("Math 301 questions");
    expect(screen.getByText("Remarking regulations")).toBeInTheDocument();

    const searchInput = screen.getByLabelText("Search chats");
    fireEvent.change(searchInput, { target: { value: "remarking" } });

    expect(screen.queryByText("Math 301 questions")).not.toBeInTheDocument();
    expect(screen.getByText("Remarking regulations")).toBeInTheDocument();
  });

  it("edits a user message and resends it as a new turn", async () => {
    global.fetch = mockFetchRouter([
      { method: "GET", match: (url) => url.endsWith("/health"), respond: () => jsonResponse({ status: "healthy" }) },
      { method: "GET", match: (url) => url.endsWith("/chats"), respond: () => jsonResponse({ chats: [] }) },
      {
        method: "POST",
        match: (url) => url.endsWith("/ask/stream"),
        respond: () =>
          sseResponse([
            ["start", { chat_id: "new-chat" }],
            ["token", { delta: "An answer." }],
            [
              "done",
              {
                chat_id: "new-chat",
                message_id: 11,
                answer: "An answer.",
                sources: [],
                verification: { status: "SUPPORTED", overlap: 1 },
              },
            ],
          ]),
      },
    ]);

    render(<App />);

    const textarea = await screen.findByPlaceholderText("Ask GUC Friend...");
    fireEvent.change(textarea, { target: { value: "original question" } });
    fireEvent.keyDown(textarea, { key: "Enter" });

    await screen.findByText("An answer.");
    expect(screen.getByText("original question")).toBeInTheDocument();

    fireEvent.mouseOver(screen.getByText("original question"));
    fireEvent.click(screen.getByTitle("Edit and resend"));

    const editBox = screen.getByDisplayValue("original question");
    fireEvent.change(editBox, { target: { value: "edited question" } });
    fireEvent.click(screen.getByText("Send"));

    // Sent as a new turn -- the original stays, a new one is added.
    await waitFor(() => {
      expect(screen.getByText("original question")).toBeInTheDocument();
      expect(screen.getByText("edited question")).toBeInTheDocument();
    });
  });
});

describe("Voice", () => {
  const voiceOn = {
    method: "GET",
    match: (url) => url.endsWith("/voice/config"),
    respond: () =>
      jsonResponse({ stt_enabled: true, tts_enabled: true, stt_language: "auto", max_audio_seconds: 120 }),
  };

  function wavResponse() {
    return {
      ok: true,
      status: 200,
      blob: async () => new Blob([new Uint8Array([82, 73, 70, 70])], { type: "audio/wav" }),
    };
  }

  it("records a voice question and drops the transcript into the composer (not auto-sent)", async () => {
    global.fetch = mockFetchRouter([
      { method: "GET", match: (url) => url.endsWith("/health"), respond: () => jsonResponse({ status: "healthy" }) },
      { method: "GET", match: (url) => url.endsWith("/chats"), respond: () => jsonResponse({ chats: [] }) },
      voiceOn,
      {
        method: "POST",
        match: (url) => url.endsWith("/voice/stt"),
        respond: () =>
          jsonResponse({
            transcript: "tell me about math three oh one",
            normalized: "tell me about MATH 301",
            language: "en",
            duration_seconds: 2.1,
          }),
      },
    ]);

    render(<App />);
    await screen.findByText(/Hi! I'm GUC Friend/);

    fireEvent.click(await screen.findByRole("button", { name: "Record a voice question" }));

    // Now recording -> stop.
    fireEvent.click(await screen.findByRole("button", { name: "Stop recording" }));

    const textarea = await screen.findByPlaceholderText("Ask GUC Friend...");
    await waitFor(() => expect(textarea.value).toBe("tell me about MATH 301"));

    // It was NOT sent -- no user message bubble yet.
    expect(screen.queryByText("tell me about MATH 301", { selector: ".message-content" })).not.toBeInTheDocument();
  });

  it("hides the mic when STT is disabled by the backend", async () => {
    global.fetch = mockFetchRouter([
      { method: "GET", match: (url) => url.endsWith("/health"), respond: () => jsonResponse({ status: "healthy" }) },
      { method: "GET", match: (url) => url.endsWith("/chats"), respond: () => jsonResponse({ chats: [] }) },
      {
        method: "GET",
        match: (url) => url.endsWith("/voice/config"),
        respond: () => jsonResponse({ stt_enabled: false, tts_enabled: false }),
      },
    ]);

    render(<App />);
    await screen.findByText(/Hi! I'm GUC Friend/);

    expect(screen.queryByRole("button", { name: "Record a voice question" })).not.toBeInTheDocument();
  });

  it("shows a clear message when microphone permission is denied", async () => {
    const original = navigator.mediaDevices.getUserMedia;
    navigator.mediaDevices.getUserMedia = vi.fn(() =>
      Promise.reject(Object.assign(new Error("denied"), { name: "NotAllowedError" }))
    );

    global.fetch = mockFetchRouter([
      { method: "GET", match: (url) => url.endsWith("/health"), respond: () => jsonResponse({ status: "healthy" }) },
      { method: "GET", match: (url) => url.endsWith("/chats"), respond: () => jsonResponse({ chats: [] }) },
      voiceOn,
    ]);

    render(<App />);
    await screen.findByText(/Hi! I'm GUC Friend/);

    fireEvent.click(await screen.findByRole("button", { name: "Record a voice question" }));

    expect(await screen.findByRole("alert")).toHaveTextContent(/microphone access was blocked/i);

    navigator.mediaDevices.getUserMedia = original;
  });

  it("reads an answer aloud, and a TTS failure never removes the answer text", async () => {
    let ttsShouldFail = false;

    global.fetch = mockFetchRouter([
      { method: "GET", match: (url) => url.endsWith("/health"), respond: () => jsonResponse({ status: "healthy" }) },
      { method: "GET", match: (url) => url.endsWith("/chats"), respond: () => jsonResponse({ chats: [] }) },
      voiceOn,
      {
        method: "POST",
        match: (url) => url.endsWith("/ask/stream"),
        respond: () =>
          sseResponse([
            ["start", { chat_id: "c1" }],
            ["token", { delta: "You may miss no more than 25% of tutorials." }],
            [
              "done",
              {
                chat_id: "c1",
                message_id: 7,
                answer: "You may miss no more than 25% of tutorials.",
                sources: [],
                verification: { status: "SUPPORTED", overlap: 1 },
              },
            ],
          ]),
      },
      {
        method: "POST",
        match: (url) => url.endsWith("/voice/tts"),
        respond: () => (ttsShouldFail ? jsonResponse({ error: {} }, false, 503) : wavResponse()),
      },
    ]);

    render(<App />);

    const textarea = await screen.findByPlaceholderText("Ask GUC Friend...");
    fireEvent.change(textarea, { target: { value: "attendance rule" } });
    fireEvent.keyDown(textarea, { key: "Enter" });

    await screen.findByText("You may miss no more than 25% of tutorials.");

    // Success path: play() gets called.
    fireEvent.click(screen.getByRole("button", { name: "Read answer aloud" }));
    await waitFor(() => expect(window.HTMLMediaElement.prototype.play).toHaveBeenCalled());

    // Toggle it back off so the next click starts a fresh request.
    fireEvent.click(await screen.findByRole("button", { name: "Stop reading aloud" }));

    // Failure path: the answer text is still there, an error is shown.
    ttsShouldFail = true;
    fireEvent.click(await screen.findByRole("button", { name: "Read answer aloud" }));

    expect(await screen.findByRole("alert")).toHaveTextContent(/couldn't play audio/i);
    expect(screen.getByText("You may miss no more than 25% of tutorials.")).toBeInTheDocument();
  });

  it("reads an answer aloud with the browser voice when the device has one (no server TTS)", async () => {
    const spoken = [];
    window.speechSynthesis = {
      getVoices: () => [{ name: "Microsoft Aria Online (Natural)", lang: "en-US", localService: false }],
      speak: vi.fn((u) => spoken.push(u)),
      cancel: vi.fn(),
      addEventListener: vi.fn(),
    };
    window.SpeechSynthesisUtterance = function (text) {
      this.text = text;
    };
    let ttsCalls = 0;

    global.fetch = mockFetchRouter([
      { method: "GET", match: (url) => url.endsWith("/health"), respond: () => jsonResponse({ status: "healthy" }) },
      { method: "GET", match: (url) => url.endsWith("/chats"), respond: () => jsonResponse({ chats: [] }) },
      voiceOn,
      {
        method: "POST",
        match: (url) => url.endsWith("/ask/stream"),
        respond: () =>
          sseResponse([
            ["start", { chat_id: "c1" }],
            ["token", { delta: "**Attendance** matters. Miss at most 25%." }],
            [
              "done",
              { chat_id: "c1", message_id: 7, answer: "**Attendance** matters. Miss at most 25%.", sources: [], verification: { status: "SUPPORTED", overlap: 1 } },
            ],
          ]),
      },
      {
        method: "POST",
        match: (url) => url.endsWith("/voice/tts"),
        respond: () => {
          ttsCalls += 1;
          return wavResponse();
        },
      },
    ]);

    try {
      render(<App />);
      const textarea = await screen.findByPlaceholderText("Ask GUC Friend...");
      fireEvent.change(textarea, { target: { value: "attendance rule" } });
      fireEvent.keyDown(textarea, { key: "Enter" });
      await screen.findByRole("button", { name: "Read answer aloud" });

      fireEvent.click(screen.getByRole("button", { name: "Read answer aloud" }));
      await waitFor(() => expect(window.speechSynthesis.speak).toHaveBeenCalled());
      expect(spoken[0].text).toBe("Attendance matters.");
      expect(ttsCalls).toBe(0);
    } finally {
      delete window.speechSynthesis;
      delete window.SpeechSynthesisUtterance;
    }
  });
});

