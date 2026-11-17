import { useEffect, useState } from "react";

// "GUC inbox" panel: connect the personal mail sync agent (mail_agent/),
// see what's synced, revoke the agent's token, delete all synced email.
// GUC Friend never asks for the GUC password here -- the agent keeps it in
// Windows Credential Manager on the student's own computer.

function formatWhen(value) {
  if (!value) return "never";
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? value : date.toLocaleString();
}

export default function InboxPanel({ request, onClose }) {
  const [status, setStatus] = useState(null);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [newToken, setNewToken] = useState("");
  const [copied, setCopied] = useState(false);
  const [confirmingDelete, setConfirmingDelete] = useState(false);
  const [busy, setBusy] = useState(false);

  async function loadStatus() {
    try {
      const response = await request("/mail/status");
      if (!response.ok) throw new Error(String(response.status));
      setStatus(await response.json());
      setError("");
    } catch {
      setError("Couldn't load your inbox status. Check your connection and try again.");
    }
  }

  useEffect(() => {
    loadStatus();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => {
    function onKey(event) {
      if (event.key === "Escape") onClose();
    }
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [onClose]);

  async function run(action, failureMessage) {
    setBusy(true);
    setNotice("");
    try {
      await action();
      setError("");
    } catch {
      setError(failureMessage);
    } finally {
      setBusy(false);
    }
  }

  function createToken() {
    return run(async () => {
      const response = await request("/mail/token", { method: "POST" });
      if (!response.ok) throw new Error(String(response.status));
      const body = await response.json();
      setNewToken(body.token);
      setCopied(false);
      await loadStatus();
    }, "Couldn't create a token. Nothing changed; please try again.");
  }

  function revokeToken() {
    return run(async () => {
      const response = await request("/mail/token", { method: "DELETE" });
      if (!response.ok) throw new Error(String(response.status));
      setNewToken("");
      setNotice("Token revoked. The agent can no longer add email until you create a new token.");
      await loadStatus();
    }, "Couldn't revoke the token. Please try again.");
  }

  function deleteAll() {
    return run(async () => {
      const response = await request("/mail", { method: "DELETE" });
      if (!response.ok) throw new Error(String(response.status));
      const body = await response.json();
      setConfirmingDelete(false);
      setNewToken("");
      setNotice(
        `Deleted ${body.deleted_messages} emails and revoked the agent token. Nothing from your inbox is left in GUC Friend.`
      );
      await loadStatus();
    }, "Couldn't delete your email data. Nothing was deleted; please try again.");
  }

  async function copyToken() {
    try {
      await navigator.clipboard.writeText(newToken);
      setCopied(true);
    } catch {
      setCopied(false);
    }
  }

  const count = status?.message_count ?? 0;

  return (
    <div className="inbox-overlay" role="dialog" aria-modal="true" aria-labelledby="inbox-title">
      <div className="inbox-panel">
        <div className="inbox-header">
          <h2 id="inbox-title">GUC inbox</h2>
          <button className="clear-button" onClick={onClose} aria-label="Close GUC inbox">
            Close
          </button>
        </div>

        <p className="inbox-intro">
          A small program on your own computer reads your GUC Inbox and sends the text of your
          emails here, so GUC Friend can answer from them. Your GUC password stays on your
          computer and never reaches GUC Friend. Only you can see your synced email.
        </p>

        {error && (
          <p className="inbox-error" role="alert">
            {error}
          </p>
        )}
        {notice && <p className="inbox-notice">{notice}</p>}

        {status && (
          <>
            <div className="inbox-stats">
              <div>
                <strong>{count} emails synced</strong>
              </div>
              <div>Last email received by GUC Friend: {formatWhen(status.last_ingest_at)}</div>
              <div>
                Agent token:{" "}
                {status.token_active
                  ? `active since ${formatWhen(status.token_created_at)}, last used ${formatWhen(status.token_last_used_at)}`
                  : "none"}
              </div>
            </div>

            {newToken && (
              <div className="inbox-token">
                <label htmlFor="inbox-token-value">Your agent token</label>
                <div className="inbox-token-row">
                  <input id="inbox-token-value" readOnly value={newToken} onFocus={(e) => e.target.select()} />
                  <button className="clear-button" onClick={copyToken}>
                    {copied ? "Copied" : "Copy"}
                  </button>
                </div>
                <p className="inbox-hint">
                  This is the only time this token is shown. Paste it when the agent asks for it.
                </p>
                <ol className="inbox-steps">
                  <li>Open a terminal in the <code>mail_agent</code> folder.</li>
                  <li>
                    Run <code>python -m guc_mail_agent setup</code> and enter your GUC email,
                    GUC password and this token.
                  </li>
                  <li>
                    Run <code>python -m guc_mail_agent install-task</code> to keep it syncing every
                    2 minutes.
                  </li>
                </ol>
              </div>
            )}

            <div className="inbox-actions">
              {status.token_active ? (
                <>
                  <button className="clear-button" onClick={createToken} disabled={busy}>
                    Replace token
                  </button>
                  <button className="clear-button" onClick={revokeToken} disabled={busy}>
                    Revoke token
                  </button>
                </>
              ) : (
                <button className="new-chat-button" onClick={createToken} disabled={busy}>
                  Create agent token
                </button>
              )}
            </div>

            <div className="inbox-danger">
              {confirmingDelete ? (
                <>
                  <p>
                    Delete all {count} emails from GUC Friend? This also revokes the agent token.
                    It can't be undone. Your actual GUC mailbox is not touched.
                  </p>
                  <div className="inbox-actions">
                    <button className="inbox-delete-button" onClick={deleteAll} disabled={busy}>
                      Delete {count} emails
                    </button>
                    <button className="clear-button" onClick={() => setConfirmingDelete(false)} disabled={busy}>
                      Cancel
                    </button>
                  </div>
                </>
              ) : (
                <button className="clear-button" onClick={() => setConfirmingDelete(true)} disabled={busy}>
                  Delete all my email data
                </button>
              )}
            </div>
          </>
        )}
      </div>
    </div>
  );
}
