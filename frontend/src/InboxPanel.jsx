import { useEffect, useRef, useState } from "react";

// "GUC inbox" panel.
// 1. Connect GUC: the student types their GUC email and password once.
//    GUC Friend's server signs in to the student portal (one attempt),
//    collects portal + CMS data, and -- if the import helper (a relay in
//    Egypt, since GUC mail doesn't answer our host) is online -- imports
//    email too. The password is never saved anywhere.
// 2. The personal sync agent (mail_agent/) on the student's own computer,
//    with an agent token, for automatic syncing.
// Plus: what's synced, and "delete all my email data".

const IMPORT_POLL_MS = 2000;

function importActive(job) {
  return Boolean(job) && (job.status === "queued" || job.status === "running");
}

function describeImport(job) {
  if (!job) return "";
  if (job.status === "queued") return "Waiting for the import helper to start…";
  if (job.status === "running") {
    return `Importing your last ${job.months} months of email… ${job.imported} imported so far.`;
  }
  if (job.status === "done") {
    const already = job.already_imported ? ` (${job.already_imported} were already here)` : "";
    return `Done: imported ${job.imported} new emails${already}. You can ask GUC Friend about them now.`;
  }
  return job.error_message || "The import didn't finish. Try again.";
}

const STALE_DAYS = 3;

function gucActive(job) {
  return Boolean(job) && job.status === "running";
}

function describeGuc(job, emailJob) {
  if (!job) return "";
  const portal = job.stage === "portal" && job.status === "running" ? "collecting" : "done";
  const cms = job.courses_total ? `${job.courses_done} of ${job.courses_total} courses` : "starting";
  const email = importActive(emailJob) ? " · Email: importing" : "";
  if (job.status === "failed") {
    return job.error === "signed_out"
      ? "GUC signed you out partway through. Connect again to finish."
      : "The connect didn't finish. Connect again to continue where it stopped.";
  }
  if (job.status === "stopped") return "The connect stopped before finishing. Connect again to continue where it stopped.";
  return `Portal: ${portal} · CMS: ${cms}${email}`;
}

function isStale(value) {
  if (!value) return false;
  const date = new Date(value);
  return !Number.isNaN(date.getTime()) && Date.now() - date.getTime() > STALE_DAYS * 24 * 3600 * 1000;
}

async function readErrorMessage(response, fallback) {
  try {
    const body = await response.json();
    return body?.error?.message || body?.detail || fallback;
  } catch {
    return fallback;
  }
}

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
  const [gucEmail, setGucEmail] = useState("");
  const [gucPassword, setGucPassword] = useState("");
  const [months, setMonths] = useState("3");
  const [importJob, setImportJob] = useState(null);
  const [importError, setImportError] = useState("");
  const [gucStatus, setGucStatus] = useState(null);
  const pollRef = useRef(null);
  const gucPollRef = useRef(null);

  async function loadStatus() {
    try {
      const response = await request("/mail/status");
      if (!response.ok) throw new Error(String(response.status));
      const body = await response.json();
      setStatus(body);
      if (body.import_job !== undefined) setImportJob(body.import_job);
      setError("");
    } catch {
      setError("Couldn't load your inbox status. Check your connection and try again.");
    }
  }

  async function loadGuc() {
    try {
      const response = await request("/guc/status");
      if (!response.ok) throw new Error(String(response.status));
      setGucStatus(await response.json());
    } catch {
      setGucStatus((current) => current || { available: false });
    }
  }

  useEffect(() => {
    loadStatus();
    loadGuc();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // While a connect runs, check on it every couple of seconds. These checks
  // are also what keep the server awake, hence "keep this open".
  useEffect(() => {
    if (!gucActive(gucStatus?.job)) return undefined;
    gucPollRef.current = setTimeout(loadGuc, IMPORT_POLL_MS);
    return () => clearTimeout(gucPollRef.current);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [gucStatus]);

  // While an import is queued or running, check on it every couple of seconds.
  useEffect(() => {
    if (!importActive(importJob)) return undefined;
    pollRef.current = setTimeout(async () => {
      try {
        const response = await request("/mail/import");
        if (!response.ok) throw new Error(String(response.status));
        const body = await response.json();
        setImportJob(body.job);
        if (!importActive(body.job)) loadStatus();
      } catch {
        // Network blip: schedule another check.
        setImportJob((job) => (job ? { ...job } : job));
      }
    }, IMPORT_POLL_MS);
    return () => clearTimeout(pollRef.current);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [importJob]);

  async function startConnect(event) {
    event.preventDefault();
    if (busy || gucActive(gucStatus?.job)) return;
    setBusy(true);
    setImportError("");
    setNotice("");
    try {
      const response = await request("/guc/connect", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ guc_email: gucEmail.trim(), password: gucPassword, months: Number(months) }),
      });
      if (!response.ok) {
        setImportError(
          await readErrorMessage(response, "Couldn't connect to GUC. Nothing was collected; please try again.")
        );
        return;
      }
      const body = await response.json();
      setGucStatus((current) => ({ ...(current || {}), job: body.guc_job }));
      if (body.email?.job) setImportJob(body.email.job);
      if (body.email?.status === "unavailable") {
        setNotice("Your email couldn't be imported right now; CMS and portal data are being collected.");
      } else if (body.email?.status === "busy") {
        setNotice("An email import is already running; CMS and portal data are being collected.");
      }
    } catch {
      // A timeout doesn't mean nothing happened: the server may have signed
      // in and started. Check instead of telling the student nothing was sent.
      setImportError("Couldn't confirm whether your GUC connect started. Checking its status now.");
      loadGuc();
    } finally {
      setGucPassword("");
      setBusy(false);
    }
  }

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
        `Deleted ${body.deleted_messages} emails, your CMS and portal data, and revoked the agent token. Nothing from your GUC accounts is left in GUC Friend.`
      );
      await loadStatus();
      await loadGuc();
    }, "Couldn't delete your GUC data. Nothing was deleted; please try again.");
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
          Bring your GUC email into GUC Friend so it can answer questions about it. Only you
          can see your imported email, and you can delete all of it at any time.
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

            {gucStatus?.available && (
              <form className="inbox-import" onSubmit={startConnect}>
                <h3>Connect GUC</h3>
                <p className="inbox-hint">
                  GUC Friend signs in to the GUC student portal and CMS once, and brings in your
                  notifications, schedule, grades, attendance, exam seats and course material, plus your
                  email from the period you choose. Only you can see it. Your password is used for this
                  connect only and is never saved. It also opens your other GUC services, so only enter
                  it here if you trust this GUC Friend.
                </p>
                <label htmlFor="inbox-guc-email">GUC email</label>
                <input
                  id="inbox-guc-email"
                  type="email"
                  autoComplete="username"
                  placeholder="name@student.guc.edu.eg"
                  value={gucEmail}
                  onChange={(e) => setGucEmail(e.target.value)}
                  required
                />
                <label htmlFor="inbox-guc-password">GUC password</label>
                <input
                  id="inbox-guc-password"
                  type="password"
                  autoComplete="current-password"
                  value={gucPassword}
                  onChange={(e) => setGucPassword(e.target.value)}
                  required
                />
                <label htmlFor="inbox-import-months">How far back (email)</label>
                <select id="inbox-import-months" value={months} onChange={(e) => setMonths(e.target.value)}>
                  <option value="1">Last month</option>
                  <option value="3">Last 3 months</option>
                  <option value="6">Last 6 months</option>
                </select>
                {!gucStatus.email_helper_online && (
                  <p className="inbox-hint">
                    The email import helper is offline right now, so a connect brings in CMS and portal
                    data only. Your password isn't sent to it while it's offline.
                  </p>
                )}
                {gucStatus.last_connect_at && (
                  <p className="inbox-hint">
                    Last connected: {formatWhen(gucStatus.last_connect_at)}.
                    {isStale(gucStatus.last_connect_at) && " Reconnect to refresh your CMS and portal data."}
                  </p>
                )}
                {importError && (
                  <p className="inbox-error" role="alert">
                    {importError}
                  </p>
                )}
                {gucStatus.job && (
                  <p
                    className={["failed", "stopped"].includes(gucStatus.job.status) ? "inbox-error" : "inbox-notice"}
                    role="status"
                  >
                    {describeGuc(gucStatus.job, importJob)}
                  </p>
                )}
                {gucActive(gucStatus.job) && <p className="inbox-hint">Keep this open until it finishes.</p>}
                {importJob && (
                  <p className={importJob.status === "failed" ? "inbox-error" : "inbox-notice"}>
                    {describeImport(importJob)}
                  </p>
                )}
                <div className="inbox-actions">
                  <button
                    type="submit"
                    className="new-chat-button"
                    disabled={busy || gucActive(gucStatus.job) || !gucEmail.trim() || !gucPassword}
                  >
                    {gucActive(gucStatus.job) ? "Connecting…" : "Connect GUC"}
                  </button>
                </div>
              </form>
            )}

            <h3 className="inbox-section-title">Keep it syncing automatically</h3>
            <p className="inbox-hint">
              A small program on your own computer reads your GUC Inbox every 2 minutes and sends
              new email here. Your GUC password stays on your computer.
            </p>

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
                    Delete all your GUC data from GUC Friend: {count} emails plus your CMS and portal
                    data? This also revokes the agent token. It can't be undone. Your actual GUC
                    accounts are not touched.
                  </p>
                  <div className="inbox-actions">
                    <button className="inbox-delete-button" onClick={deleteAll} disabled={busy}>
                      Delete everything
                    </button>
                    <button className="clear-button" onClick={() => setConfirmingDelete(false)} disabled={busy}>
                      Cancel
                    </button>
                  </div>
                </>
              ) : (
                <button className="clear-button" onClick={() => setConfirmingDelete(true)} disabled={busy}>
                  Delete all my GUC data
                </button>
              )}
            </div>
          </>
        )}
      </div>
    </div>
  );
}
