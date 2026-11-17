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
});
