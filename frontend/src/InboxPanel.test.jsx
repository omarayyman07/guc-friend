import { describe, it, expect, vi, afterEach } from "vitest";
import { render, screen, cleanup, fireEvent, waitFor } from "@testing-library/react";
import InboxPanel from "./InboxPanel";

function json(body, status = 200) {
  return { ok: status < 400, status, json: async () => body };
}

function fakeRequest(routes) {
  return vi.fn(async (path, options = {}) => {
    const key = `${options.method || "GET"} ${path}`;
    const handler = routes[key];
    if (!handler) throw new Error(`Unhandled ${key}`);
    return handler();
  });
}

const NOT_CONNECTED = {
  available: true,
  token_active: false,
  token_created_at: null,
  token_last_used_at: null,
  message_count: 0,
  last_ingest_at: null,
};

afterEach(cleanup);

describe("InboxPanel", () => {
  it("creates a token and shows it once with setup steps", async () => {
    const request = fakeRequest({
      "GET /mail/status": () => json(NOT_CONNECTED),
      "POST /mail/token": () => json({ token: "gfm_abc123" }),
    });

    render(<InboxPanel request={request} onClose={() => {}} />);

    fireEvent.click(await screen.findByRole("button", { name: "Create agent token" }));

    expect(await screen.findByDisplayValue("gfm_abc123")).toBeInTheDocument();
    expect(screen.getByText(/only time this token is shown/i)).toBeInTheDocument();
    expect(screen.getByText(/python -m guc_mail_agent setup/)).toBeInTheDocument();
  });

  it("asks for confirmation before deleting all email data", async () => {
    let status = { ...NOT_CONNECTED, token_active: true, message_count: 42, last_ingest_at: "2026-11-17T10:00:00+00:00" };
    const request = fakeRequest({
      "GET /mail/status": () => json(status),
      "DELETE /mail": () => {
        status = { ...NOT_CONNECTED };
        return json({ deleted_messages: 42 });
      },
    });

    render(<InboxPanel request={request} onClose={() => {}} />);

    expect(await screen.findByText(/42 emails synced/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Delete all my GUC data" }));

    expect(request).not.toHaveBeenCalledWith("/mail", expect.objectContaining({ method: "DELETE" }));
    expect(screen.getByText(/Delete all your GUC data from GUC Friend: 42 emails/)).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Delete everything" }));

    await waitFor(() =>
      expect(request).toHaveBeenCalledWith("/mail", expect.objectContaining({ method: "DELETE" }))
    );
    expect(await screen.findByText(/Deleted 42 emails/)).toBeInTheDocument();
  });

  it("can cancel the delete confirmation", async () => {
    const request = fakeRequest({
      "GET /mail/status": () => json({ ...NOT_CONNECTED, token_active: true, message_count: 3 }),
    });

    render(<InboxPanel request={request} onClose={() => {}} />);
    fireEvent.click(await screen.findByRole("button", { name: "Delete all my GUC data" }));
    fireEvent.click(screen.getByRole("button", { name: "Cancel" }));

    expect(screen.queryByText(/Delete all your GUC data/)).not.toBeInTheDocument();
    expect(request).not.toHaveBeenCalledWith("/mail", expect.objectContaining({ method: "DELETE" }));
  });

  it("revokes the agent token", async () => {
    let status = { ...NOT_CONNECTED, token_active: true, token_created_at: "2026-11-17T10:00:00+00:00" };
    const request = fakeRequest({
      "GET /mail/status": () => json(status),
      "DELETE /mail/token": () => {
        status = { ...status, token_active: false };
        return json({ revoked: 1 });
      },
    });

    render(<InboxPanel request={request} onClose={() => {}} />);
    fireEvent.click(await screen.findByRole("button", { name: "Revoke token" }));

    expect(await screen.findByRole("button", { name: "Create agent token" })).toBeInTheDocument();
  });

  it("shows a clear error when status can't be loaded", async () => {
    const request = vi.fn(async () => {
      throw new TypeError("Failed to fetch");
    });

    render(<InboxPanel request={request} onClose={() => {}} />);

    expect(await screen.findByRole("alert")).toHaveTextContent(/couldn't load your inbox status/i);
  });

  it("closes on Escape", async () => {
    const onClose = vi.fn();
    const request = fakeRequest({ "GET /mail/status": () => json(NOT_CONNECTED) });

    render(<InboxPanel request={request} onClose={onClose} />);
    await screen.findByRole("button", { name: "Create agent token" });
    fireEvent.keyDown(document, { key: "Escape" });

    expect(onClose).toHaveBeenCalled();
  });
  describe("Connect GUC", () => {
    const GUC_READY = {
      available: true, last_connect_at: null, last_status: null, portal_items: 0, cms_files: 0, job: null,
      email_import_available: true, email_helper_online: true,
    };

    function fillForm() {
      fireEvent.change(screen.getByLabelText("GUC email"), { target: { value: "me@student.guc.edu.eg" } });
      fireEvent.change(screen.getByLabelText("GUC password"), { target: { value: "my-guc-pw" } });
    }

    it("is hidden when the server doesn't offer it", async () => {
      const request = fakeRequest({
        "GET /mail/status": () => json(NOT_CONNECTED),
        "GET /guc/status": () => json({ available: false }),
      });
      render(<InboxPanel request={request} onClose={() => {}} />);
      await screen.findByRole("button", { name: "Create agent token" });
      expect(screen.queryByLabelText("GUC password")).not.toBeInTheDocument();
    });

    it("shows Connect GUC when available even if the email helper is offline", async () => {
      const request = fakeRequest({
        "GET /mail/status": () => json(NOT_CONNECTED),
        "GET /guc/status": () => json({ ...GUC_READY, email_helper_online: false }),
      });
      render(<InboxPanel request={request} onClose={() => {}} />);
      expect(await screen.findByRole("heading", { name: "Connect GUC" })).toBeInTheDocument();
      expect(screen.getByLabelText("GUC password")).toBeInTheDocument();
      expect(screen.getByText(/email import helper is offline/)).toBeInTheDocument();
    });

    it("posts guc_email, password and months to /guc/connect and clears the password", async () => {
      const request = fakeRequest({
        "GET /mail/status": () => json(NOT_CONNECTED),
        "GET /guc/status": () => json(GUC_READY),
        "POST /guc/connect": () =>
          json({ guc_job: { status: "running", stage: "portal", courses_done: 0, courses_total: 0, files_done: 0 },
                 email: { status: "queued", job: null } }, 202),
      });
      render(<InboxPanel request={request} onClose={() => {}} />);
      await screen.findByLabelText("GUC password");
      fillForm();
      fireEvent.click(screen.getByRole("button", { name: "Connect GUC" }));

      await waitFor(() =>
        expect(request).toHaveBeenCalledWith("/guc/connect", expect.objectContaining({ method: "POST" }))
      );
      const [, options] = request.mock.calls.find(([path]) => path === "/guc/connect");
      expect(JSON.parse(options.body)).toEqual({ guc_email: "me@student.guc.edu.eg", password: "my-guc-pw", months: 3 });
      await waitFor(() => expect(screen.getByLabelText("GUC password")).toHaveValue(""));
    });

    it("shows the server's wrong-password message", async () => {
      const request = fakeRequest({
        "GET /mail/status": () => json(NOT_CONNECTED),
        "GET /guc/status": () => json(GUC_READY),
        "POST /guc/connect": () =>
          json({ error: { code: "http_400", message: "GUC rejected that email or password. GUC Friend uses the name before @ as your GUC username." } }, 400),
      });
      render(<InboxPanel request={request} onClose={() => {}} />);
      await screen.findByLabelText("GUC password");
      fillForm();
      fireEvent.click(screen.getByRole("button", { name: "Connect GUC" }));
      expect(await screen.findByRole("alert")).toHaveTextContent(/name before @/);
      expect(screen.getByLabelText("GUC password")).toHaveValue("");
    });

    it("polls status and shows per-source progress and the keep-open line", async () => {
      let polls = 0;
      const running = { status: "running", stage: "cms", courses_done: 3, courses_total: 7, files_done: 40 };
      const request = fakeRequest({
        "GET /mail/status": () => json(NOT_CONNECTED),
        "GET /guc/status": () => {
          polls += 1;
          return json({ ...GUC_READY, job: polls < 3 ? running : { ...running, status: "done", stage: "finished", courses_done: 7 } });
        },
      });
      render(<InboxPanel request={request} onClose={() => {}} />);
      expect(await screen.findByText(/Portal: done · CMS: 3 of 7 courses/)).toBeInTheDocument();
      expect(screen.getByText("Keep this open until it finishes.")).toBeInTheDocument();
      expect(await screen.findByText(/CMS: 7 of 7 courses/, {}, { timeout: 6000 })).toBeInTheDocument();
      expect(polls).toBeGreaterThan(1);
    });

    it("re-checks the status when the connect request times out instead of claiming nothing was sent", async () => {
      let statusCalls = 0;
      const request = vi.fn(async (path, options = {}) => {
        const key = `${options.method || "GET"} ${path}`;
        if (key === "GET /mail/status") return json(NOT_CONNECTED);
        if (key === "GET /guc/status") {
          statusCalls += 1;
          return json(GUC_READY);
        }
        if (key === "POST /guc/connect") throw new DOMException("The operation was aborted.", "AbortError");
        throw new Error(`Unhandled ${key}`);
      });
      render(<InboxPanel request={request} onClose={() => {}} />);
      await screen.findByLabelText("GUC password");
      fillForm();
      fireEvent.click(screen.getByRole("button", { name: "Connect GUC" }));
      expect(await screen.findByRole("alert")).toHaveTextContent(/couldn't confirm/i);
      expect(screen.queryByText(/Nothing was sent/)).not.toBeInTheDocument();
      await waitFor(() => expect(statusCalls).toBeGreaterThan(1));
    });

    it("shows a reconnect hint when the last connect is older than 3 days", async () => {
      const old = new Date(Date.now() - 4 * 24 * 3600 * 1000).toISOString();
      const request = fakeRequest({
        "GET /mail/status": () => json(NOT_CONNECTED),
        "GET /guc/status": () => json({ ...GUC_READY, last_connect_at: old, last_status: "done", portal_items: 50 }),
      });
      render(<InboxPanel request={request} onClose={() => {}} />);
      expect(await screen.findByText(/Reconnect to refresh/)).toBeInTheDocument();
    });

    it("shows a wrong-password failure from the email import", async () => {
      const request = fakeRequest({
        "GET /mail/status": () =>
          json({
            ...NOT_CONNECTED,
            import_job: {
              id: "j1", status: "failed", months: 3, imported: 0, already_imported: 0,
              error: "wrong_password", error_message: "GUC rejected that email or password. Nothing was imported.",
            },
          }),
        "GET /guc/status": () => json(GUC_READY),
      });
      render(<InboxPanel request={request} onClose={() => {}} />);
      expect(await screen.findByText(/Nothing was imported/)).toBeInTheDocument();
    });
  });
});
