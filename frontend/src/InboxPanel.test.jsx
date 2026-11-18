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
    fireEvent.click(screen.getByRole("button", { name: "Delete all my email data" }));

    expect(request).not.toHaveBeenCalledWith("/mail", expect.objectContaining({ method: "DELETE" }));
    expect(screen.getByText(/Delete all 42 emails from GUC Friend/)).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Delete 42 emails" }));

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
    fireEvent.click(await screen.findByRole("button", { name: "Delete all my email data" }));
    fireEvent.click(screen.getByRole("button", { name: "Cancel" }));

    expect(screen.queryByText(/Delete all 3 emails/)).not.toBeInTheDocument();
    expect(request).toHaveBeenCalledTimes(1);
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
  describe("import with GUC sign-in", () => {
    const WITH_IMPORT = { ...NOT_CONNECTED, import_available: true, import_helper_online: true, import_job: null };

    function fillForm() {
      fireEvent.change(screen.getByLabelText("GUC email"), { target: { value: "me@student.guc.edu.eg" } });
      fireEvent.change(screen.getByLabelText("GUC password"), { target: { value: "my-guc-pw" } });
    }

    it("is hidden when the server doesn't offer it", async () => {
      const request = fakeRequest({ "GET /mail/status": () => json(NOT_CONNECTED) });
      render(<InboxPanel request={request} onClose={() => {}} />);
      await screen.findByRole("button", { name: "Create agent token" });
      expect(screen.queryByLabelText("GUC password")).not.toBeInTheDocument();
    });

    it("sends the sign-in once, clears the password, and follows the import until done", async () => {
      let polls = 0;
      let job = null;
      const request = fakeRequest({
        "GET /mail/status": () => json({ ...WITH_IMPORT, import_job: job }),
        "POST /mail/import": () => {
          job = { id: "j1", status: "queued", months: 3, imported: 0, already_imported: 0, error: null };
          return json(job, 202);
        },
        "GET /mail/import": () => {
          polls += 1;
          job = { id: "j1", status: "done", months: 3, imported: 12, already_imported: 0, error: null };
          return json({ job });
        },
      });

      render(<InboxPanel request={request} onClose={() => {}} />);
      await screen.findByLabelText("GUC password");
      fillForm();
      fireEvent.click(screen.getByRole("button", { name: "Import my email" }));

      expect(await screen.findByText(/Waiting for the import helper/)).toBeInTheDocument();
      const [, options] = request.mock.calls.find(([path, opts]) => path === "/mail/import" && opts?.method === "POST");
      expect(JSON.parse(options.body)).toEqual({ guc_email: "me@student.guc.edu.eg", password: "my-guc-pw", months: 3 });
      expect(screen.getByLabelText("GUC password")).toHaveValue("");

      expect(await screen.findByText(/imported 12 new emails/, {}, { timeout: 4000 })).toBeInTheDocument();
      expect(polls).toBeGreaterThan(0);
      expect(screen.getByRole("button", { name: "Import again" })).toBeInTheDocument();
    });

    it("shows the server's reason when the import can't start", async () => {
      const request = fakeRequest({
        "GET /mail/status": () => json(WITH_IMPORT),
        "POST /mail/import": () =>
          json({ error: { code: "http_503", message: "The import helper is offline right now, so nothing was sent." } }, 503),
      });

      render(<InboxPanel request={request} onClose={() => {}} />);
      await screen.findByLabelText("GUC password");
      fillForm();
      fireEvent.click(screen.getByRole("button", { name: "Import my email" }));

      expect(await screen.findByRole("alert")).toHaveTextContent(/helper is offline/);
      expect(screen.getByLabelText("GUC password")).toHaveValue("");
    });

    it("warns before sending anything when the helper is offline", async () => {
      const request = fakeRequest({
        "GET /mail/status": () => json({ ...WITH_IMPORT, import_helper_online: false }),
      });
      render(<InboxPanel request={request} onClose={() => {}} />);
      expect(await screen.findByText(/import helper is offline right now/)).toBeInTheDocument();
    });

    it("shows a wrong-password failure from the import", async () => {
      const request = fakeRequest({
        "GET /mail/status": () =>
          json({
            ...WITH_IMPORT,
            import_job: {
              id: "j1", status: "failed", months: 3, imported: 0, already_imported: 0,
              error: "wrong_password", error_message: "GUC rejected that email or password. Nothing was imported.",
            },
          }),
      });
      render(<InboxPanel request={request} onClose={() => {}} />);
      expect(await screen.findByText(/GUC rejected that email or password/)).toBeInTheDocument();
    });
  });
});
