import { useEffect, useState, type FormEvent, type ReactNode } from "react";
import { Link, NavLink, Navigate, Route, Routes, useNavigate, useParams } from "react-router-dom";
import { useAuth } from "./AuthContext";
import { API_BASE, ApiError, apiRequest } from "./api";
import { errorMessage } from "./errors";
import { AboutPage, PublicUnitsPage, PublicUnitReportPage, VerifyPage } from "../public/PublicPages";
import type { Assignment, Election, Invite, Organisation, UnitRow, UploadDetail, UploadSummary, UserMe } from "./types";

function ErrorBanner({ error }: { error: string | null }) {
  if (!error) return null;
  return <div className="alert error" role="alert">{error}</div>;
}

function ReasonHint() {
  return <p className="hint">Permanent ledger record. Do not include personal details such as names, phone numbers or addresses. Maximum 500 characters.</p>;
}

function LoginPage() {
  const { login, user, loading } = useAuth();
  const navigate = useNavigate();
  const [identifier, setIdentifier] = useState("");
  const [secret, setSecret] = useState("");
  const [error, setError] = useState<string | null>(null);

  if (!loading && user) navigate("/console", { replace: true });

  async function submit(event: FormEvent) {
    event.preventDefault();
    setError(null);
    try {
      await login(identifier, secret);
      navigate("/console", { replace: true });
    } catch (caught) {
      setError(errorMessage(caught instanceof ApiError ? caught.code : "INTERNAL"));
    }
  }

  return (
    <main className="login-shell">
      <form className="login-card" onSubmit={submit}>
        <div className="brand-mark">TT</div>
        <p className="eyebrow">TallyTrail</p>
        <h1>Admin console</h1>
        <ErrorBanner error={error} />
        <label>Email or phone<input value={identifier} onChange={(event) => setIdentifier(event.target.value)} required /></label>
        <label>Password or PIN<input type="password" value={secret} onChange={(event) => setSecret(event.target.value)} required /></label>
        <button className="primary" type="submit">Sign in</button>
      </form>
    </main>
  );
}

export function Guard({ roles, children }: { roles: UserMe["role"][]; children: ReactNode }) {
  const { user, loading } = useAuth();
  if (loading) return <main className="loading">Loading console…</main>;
  if (!user) return <Navigate to="/console/login" replace />;
  if (!roles.includes(user.role)) return <Navigate to="/console" replace />;
  return <>{children}</>;
}

export function canAccessRole(role: UserMe["role"], roles: UserMe["role"][]): boolean {
  return roles.includes(role);
}

function ConsoleLayout({ children }: { children: ReactNode }) {
  const { user, logout } = useAuth();
  if (!user) return null;
  const orgAdmin = user.role === "ORG_ADMIN";
  const platformAdmin = user.role === "PLATFORM_ADMIN";

  return (
    <div className="app-shell">
      <aside className="sidebar">
        <div className="brand"><div className="brand-mark small">TT</div><span>TallyTrail</span></div>
        <nav>
          {platformAdmin && <>
            <NavLink to="/console/platform/organisations">Organisations</NavLink>
            <NavLink to="/console/platform/election">Election</NavLink>
          </>}
          {orgAdmin && <>
            <NavLink to="/console/units">Units</NavLink>
            <NavLink to="/console/invites">Invite people</NavLink>
            <NavLink to="/console/approvals">Approvals</NavLink>
            <NavLink to="/console/uploaders">Uploaders</NavLink>
            <NavLink to="/console/uploads">Uploads</NavLink>
          </>}
        </nav>
        <div className="user-card"><strong>{user.display_name}</strong><span>{user.pseudonym}</span></div>
        <button className="text-button" onClick={() => void logout()}>Sign out</button>
      </aside>
      <div className="main-area">
        {user.org.status === "PENDING" && <div className="pending-banner">Your organisation is awaiting approval</div>}
        <main className="content">{children}</main>
      </div>
    </div>
  );
}

function PageTitle({ title, description }: { title: string; description?: string }) {
  return <header className="page-title"><h1>{title}</h1>{description && <p>{description}</p>}</header>;
}

function PlatformOrganisations() {
  const [items, setItems] = useState<Organisation[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [reason, setReason] = useState<Record<string, string>>({});

  async function load() {
    const body = await apiRequest<{ items: Organisation[] }>("/platform/orgs");
    setItems(body.items);
  }

  useEffect(() => { void load().catch((caught) => setError(errorMessage(caught instanceof ApiError ? caught.code : "INTERNAL"))); }, []);

  async function approve(id: string) {
    setError(null);
    try {
      await apiRequest(`/platform/orgs/${id}/approve`, { method: "POST", body: "{}" });
      await load();
    } catch (caught) { setError(errorMessage(caught instanceof ApiError ? caught.code : "INTERNAL")); }
  }

  async function suspend(id: string) {
    const text = reason[id]?.trim() ?? "";
    if (text.length < 10) { setError("A suspend reason of at least 10 characters is required."); return; }
    setError(null);
    try {
      await apiRequest(`/platform/orgs/${id}/suspend`, { method: "POST", body: JSON.stringify({ reason: text }) });
      await load();
    } catch (caught) { setError(errorMessage(caught instanceof ApiError ? caught.code : "INTERNAL")); }
  }

  return (
    <ConsoleLayout>
      <PageTitle title="Organisations" description="Approve requests and suspend organisations." />
      <ErrorBanner error={error} />
      <div className="table-card">
        <table><thead><tr><th>Organisation</th><th>Type</th><th>Status</th><th>Actions</th></tr></thead><tbody>
          {items.map((org) => <tr key={org.id}>
            <td><strong>{org.name}</strong>{org.party_label && <div className="muted">Party {org.party_label}</div>}</td>
            <td>{org.type}</td><td><span className={`badge ${org.status.toLowerCase()}`}>{org.status}</span></td>
            <td>
              {org.status === "PENDING" && <button className="primary compact" onClick={() => void approve(org.id)}>Approve</button>}
              {org.status !== "SUSPENDED" && <div><div className="inline-action"><input aria-label={`Suspend reason for ${org.name}`} placeholder="Suspend reason" value={reason[org.id] ?? ""} onChange={(event) => setReason({ ...reason, [org.id]: event.target.value })} /><button className="danger compact" onClick={() => void suspend(org.id)}>Suspend</button></div><ReasonHint /></div>}
            </td>
          </tr>)}
        </tbody></table>
      </div>
    </ConsoleLayout>
  );
}

function ElectionPage() {
  const [election, setElection] = useState<Election | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [form, setForm] = useState({ name: "", polls_open_at: "", polls_close_at: "", roster_freeze_at: "", auto_reveal_after_hours: 24 });

  async function load() {
    try {
      const body = await apiRequest<Election>("/elections/current");
      setElection(body);
      setForm({ name: body.name, polls_open_at: body.polls_open_at, polls_close_at: body.polls_close_at, roster_freeze_at: body.roster_freeze_at ?? "", auto_reveal_after_hours: body.auto_reveal_after_hours });
    } catch (caught) {
      if (caught instanceof ApiError && caught.code === "NOT_FOUND") setElection(null);
      else setError(errorMessage(caught instanceof ApiError ? caught.code : "INTERNAL"));
    }
  }
  useEffect(() => { void load(); }, []);

  async function save(event: FormEvent) {
    event.preventDefault();
    setError(null);
    const body = { ...form, roster_freeze_at: form.roster_freeze_at || null };
    try {
      if (election) await apiRequest(`/platform/elections/${election.id}`, { method: "PATCH", body: JSON.stringify(body) });
      else await apiRequest("/platform/elections", { method: "POST", body: JSON.stringify(body) });
      await load();
    } catch (caught) { setError(errorMessage(caught instanceof ApiError ? caught.code : "INTERNAL")); }
  }

  const locked = election?.phase === "POLLING" || election?.phase === "CLOSED";
  return (
    <ConsoleLayout>
      <PageTitle title="Election" description={election ? `Phase: ${election.phase}` : "No election is configured."} />
      <ErrorBanner error={error} />
      {locked && <div className="alert">Election times cannot be changed while polling is active or after closure.</div>}
      <form className="panel form-grid" onSubmit={save}>
        <label>Name<input value={form.name} onChange={(event) => setForm({ ...form, name: event.target.value })} required /></label>
        <label>Polls open<input type="datetime-local" disabled={locked} value={form.polls_open_at.slice(0, 16)} onChange={(event) => setForm({ ...form, polls_open_at: `${event.target.value}:00Z` })} required /></label>
        <label>Polls close<input type="datetime-local" disabled={locked} value={form.polls_close_at.slice(0, 16)} onChange={(event) => setForm({ ...form, polls_close_at: `${event.target.value}:00Z` })} required /></label>
        <label>Roster freeze<input type="datetime-local" disabled={locked} value={form.roster_freeze_at.slice(0, 16)} onChange={(event) => setForm({ ...form, roster_freeze_at: `${event.target.value}:00Z` })} /></label>
        <label>Auto-reveal hours<input type="number" min={1} max={168} value={form.auto_reveal_after_hours} onChange={(event) => setForm({ ...form, auto_reveal_after_hours: Number(event.target.value) })} /></label>
        <button className="primary" type="submit" disabled={locked && false}>{election ? "Save changes" : "Create election"}</button>
      </form>
    </ConsoleLayout>
  );
}

function UnitsPage() {
  const [items, setItems] = useState<UnitRow[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [filters, setFilters] = useState({ state: "", lga: "", ward: "", assigned: "" });

  async function load() {
    const params = new URLSearchParams();
    if (filters.state) params.set("state", filters.state);
    if (filters.lga) params.set("lga", filters.lga);
    if (filters.ward) params.set("ward", filters.ward);
    if (filters.assigned) params.set("assigned", filters.assigned);
    const body = await apiRequest<{ items: UnitRow[] }>(`/org/units${params.size ? `?${params}` : ""}`);
    setItems(body.items);
  }
  useEffect(() => { void load().catch((caught) => setError(errorMessage(caught instanceof ApiError ? caught.code : "INTERNAL"))); }, []);

  return (
    <ConsoleLayout>
      <PageTitle title="Units" description="Polling units assigned to this organisation." />
      <ErrorBanner error={error} />
      <div className="filters">
        <input placeholder="State" value={filters.state} onChange={(event) => setFilters({ ...filters, state: event.target.value })} />
        <input placeholder="LGA" value={filters.lga} onChange={(event) => setFilters({ ...filters, lga: event.target.value })} />
        <input placeholder="Ward" value={filters.ward} onChange={(event) => setFilters({ ...filters, ward: event.target.value })} />
        <select value={filters.assigned} onChange={(event) => setFilters({ ...filters, assigned: event.target.value })}><option value="">Any assignment</option><option value="true">Assigned</option><option value="false">Unassigned</option></select>
        <button onClick={() => void load()}>Apply</button>
      </div>
      <div className="cards">
        {items.map((row) => <article className="unit-card" key={row.unit.pu_id}>
          <div><span className="eyebrow">{row.unit.pu_id}</span><h2>{row.unit.ward}</h2><p className="muted">{row.unit.lga}, {row.unit.state}</p></div>
          <dl><div><dt>Uploader</dt><dd>{row.assignment ? `${row.assignment.display_name} (${row.assignment.pseudonym})` : "No uploader"}</dd></div><div><dt>Uploads</dt><dd>{row.my_upload_count}</dd></div><div><dt>Flags</dt><dd>{row.my_flag_count}</dd></div></dl>
          <div className="card-actions"><Link className="button" to={`/console/invites?pu_id=${row.unit.pu_id}`}>{row.assignment ? "View assignment" : "Invite uploader"}</Link></div>
        </article>)}
      </div>
    </ConsoleLayout>
  );
}

function InvitesPage() {
  const { user } = useAuth();
  const [units, setUnits] = useState<UnitRow[]>([]);
  const [election, setElection] = useState<Election | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [success, setSuccess] = useState<string | null>(null);
  const [officer, setOfficer] = useState({ name: "", phone: "", email: "", pu_id: "", reason: "" });
  const [admin, setAdmin] = useState({ name: "", phone: "", email: "", reason: "" });

  useEffect(() => {
    void apiRequest<{ items: UnitRow[] }>("/org/units").then((body) => setUnits(body.items)).catch((caught) => setError(errorMessage(caught instanceof ApiError ? caught.code : "INTERNAL")));
    void apiRequest<Election>("/elections/current").then(setElection).catch(() => setElection(null));
  }, []);

  const frozen = Boolean(election?.roster_freeze_at && new Date(election.roster_freeze_at).getTime() <= Date.now());

  async function inviteOfficer(event: FormEvent) {
    event.preventDefault();
    setError(null); setSuccess(null);
    if (frozen && officer.reason.trim().length < 10) { setError("A post-freeze reason of at least 10 characters is required."); return; }
    if (!officer.phone && !officer.email) { setError("Enter a phone number or email."); return; }
    try {
      await apiRequest("/org/invites", { method: "POST", body: JSON.stringify({
        role: "OFFICER", election_id: election?.id ?? null, invitee_name: officer.name,
        invitee_email: officer.email || null, invitee_phone: officer.phone || null,
        pu_id: officer.pu_id, reason: frozen ? officer.reason : null,
      }) });
      setSuccess("Invite proposed. It now needs approval from another admin.");
      setOfficer({ name: "", phone: "", email: "", pu_id: "", reason: "" });
    } catch (caught) { setError(errorMessage(caught instanceof ApiError ? caught.code : "INTERNAL")); }
  }

  async function inviteAdmin(event: FormEvent) {
    event.preventDefault();
    setError(null); setSuccess(null);
    if (!admin.phone && !admin.email) { setError("Enter a phone number or email."); return; }
    if (frozen && admin.reason.trim().length < 10) { setError("A post-freeze reason of at least 10 characters is required."); return; }
    try {
      await apiRequest("/org/invites", { method: "POST", body: JSON.stringify({
        role: "ORG_ADMIN", invitee_name: admin.name, invitee_email: admin.email || null,
        invitee_phone: admin.phone || null, reason: frozen ? admin.reason : null,
      }) });
      setSuccess("Second-admin invite proposed.");
      setAdmin({ name: "", phone: "", email: "", reason: "" });
    } catch (caught) { setError(errorMessage(caught instanceof ApiError ? caught.code : "INTERNAL")); }
  }

  const disabled = user?.org.status !== "APPROVED";
  return (
    <ConsoleLayout>
      <PageTitle title="Invite people" description="Invites require approval by a different organisation admin." />
      {frozen && <div className="alert">The roster is frozen. Every new invite requires a permanent reason.</div>}
      {success && <div className="alert success" role="status">{success}</div>}
      <ErrorBanner error={error} />
      <div className="two-column">
        <form className="panel" onSubmit={inviteOfficer}>
          <h2>Invite an officer</h2>
          <label>Name<input value={officer.name} onChange={(event) => setOfficer({ ...officer, name: event.target.value })} required /></label>
          <label>Phone<input value={officer.phone} placeholder="+234…" onChange={(event) => setOfficer({ ...officer, phone: event.target.value })} /></label>
          <label>Email<input type="email" value={officer.email} onChange={(event) => setOfficer({ ...officer, email: event.target.value })} /></label>
          <label>Polling unit<select value={officer.pu_id} onChange={(event) => setOfficer({ ...officer, pu_id: event.target.value })} required><option value="">Select unit</option>{units.map((row) => <option key={row.unit.pu_id} value={row.unit.pu_id}>{row.unit.pu_id} — {row.unit.ward}</option>)}</select></label>
          {frozen && <label>Post-freeze reason<textarea minLength={10} maxLength={500} value={officer.reason} onChange={(event) => setOfficer({ ...officer, reason: event.target.value })} required /><ReasonHint /></label>}
          <button className="primary" type="submit" disabled={disabled}>Propose invite</button>
        </form>
        <form className="panel" onSubmit={inviteAdmin}>
          <h2>Invite another admin</h2>
          <label>Name<input value={admin.name} onChange={(event) => setAdmin({ ...admin, name: event.target.value })} required /></label>
          <label>Phone<input value={admin.phone} placeholder="+234…" onChange={(event) => setAdmin({ ...admin, phone: event.target.value })} /></label>
          <label>Email<input type="email" value={admin.email} onChange={(event) => setAdmin({ ...admin, email: event.target.value })} /></label>
          {frozen && <label>Post-freeze reason<textarea minLength={10} maxLength={500} value={admin.reason} onChange={(event) => setAdmin({ ...admin, reason: event.target.value })} required /><ReasonHint /></label>}
          <button className="primary" type="submit" disabled={disabled}>Propose admin invite</button>
        </form>
      </div>
    </ConsoleLayout>
  );
}

export function CodeModal({ code, onClose }: { code: string; onClose: () => void }) {
  const [confirmed, setConfirmed] = useState(false);
  return (
    <div className="modal-backdrop" role="presentation">
      <section className="modal" role="dialog" aria-modal="true" aria-labelledby="code-title">
        <p className="eyebrow">One-time invite code</p>
        <h2 id="code-title">Give this code only to the invitee</h2>
        <div className="one-time-code" data-testid="one-time-code">{code}</div>
        <button className="secondary" onClick={() => void navigator.clipboard?.writeText(code)}>Copy code</button>
        <label className="check"><input type="checkbox" checked={confirmed} onChange={(event) => setConfirmed(event.target.checked)} /> I have given this code to the person</label>
        <button className="primary" onClick={onClose} disabled={!confirmed}>Close</button>
      </section>
    </div>
  );
}

function ApprovalsPage() {
  const { user } = useAuth();
  const [items, setItems] = useState<Invite[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [code, setCode] = useState<string | null>(null);

  async function load() {
    const body = await apiRequest<{ items: Invite[] }>("/org/invites?status=PROPOSED");
    setItems(body.items);
  }
  useEffect(() => { void load().catch((caught) => setError(errorMessage(caught instanceof ApiError ? caught.code : "INTERNAL"))); }, []);

  async function approve(invite: Invite) {
    setError(null);
    if (invite.proposed_by === user?.pseudonym) return;
    try {
      const body = await apiRequest<{ invite: Invite; one_time_code: string }>(`/org/invites/${invite.id}/approve`, { method: "POST", body: "{}" });
      setCode(body.one_time_code);
      await load();
    } catch (caught) { setError(errorMessage(caught instanceof ApiError ? caught.code : "INTERNAL")); }
  }

  async function revoke(invite: Invite) {
    setError(null);
    try { await apiRequest(`/org/invites/${invite.id}/revoke`, { method: "POST", body: JSON.stringify({ reason: "Invite no longer needed" }) }); await load(); }
    catch (caught) { setError(errorMessage(caught instanceof ApiError ? caught.code : "INTERNAL")); }
  }

  return (
    <ConsoleLayout>
      <PageTitle title="Invite approvals" description="A different admin must approve each invite." />
      <ErrorBanner error={error} />
      <div className="table-card"><table><thead><tr><th>Invitee</th><th>Type</th><th>Unit</th><th>Status</th><th>Actions</th></tr></thead><tbody>
        {items.map((invite) => {
          const proposer = invite.proposed_by === user?.pseudonym;
          return <tr key={invite.id}><td><strong>{invite.invitee_name}</strong><div className="muted">{invite.invitee_phone ?? invite.invitee_email}</div></td><td>{invite.role === "OFFICER" ? "Officer" : "Org admin"}</td><td>{invite.pu_id ?? "—"}</td><td>{invite.status}</td><td>{proposer ? <span className="waiting">Waiting for another admin</span> : <><button className="primary compact" onClick={() => void approve(invite)}>Approve</button> <button className="danger compact" onClick={() => void revoke(invite)}>Revoke</button></>}</td></tr>;
        })}
      </tbody></table></div>
      {code && <CodeModal code={code} onClose={() => setCode(null)} />}
    </ConsoleLayout>
  );
}

function UploadersPage() {
  const [items, setItems] = useState<Assignment[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [reasons, setReasons] = useState<Record<string, string>>({});

  async function load() {
    const body = await apiRequest<{ items: Assignment[] }>("/org/assignments?active=true");
    setItems(body.items);
  }
  useEffect(() => { void load().catch((caught) => setError(errorMessage(caught instanceof ApiError ? caught.code : "INTERNAL"))); }, []);

  async function revoke(assignment: Assignment) {
    const reason = reasons[assignment.id]?.trim() ?? "";
    if (reason.length < 10) { setError("A revoke reason of at least 10 characters is required."); return; }
    setError(null);
    try {
      await apiRequest(`/org/assignments/${assignment.id}/revoke`, { method: "POST", body: JSON.stringify({ reason }) });
      await load();
    } catch (caught) { setError(errorMessage(caught instanceof ApiError ? caught.code : "INTERNAL")); }
  }

  return (
    <ConsoleLayout>
      <PageTitle title="Uploaders" description="Active officers assigned to polling units." />
      <ErrorBanner error={error} />
      <div className="table-card"><table><thead><tr><th>Uploader</th><th>Unit</th><th>Assigned</th><th>Revoke</th></tr></thead><tbody>
        {items.map((assignment) => <tr key={assignment.id}><td><strong>{assignment.user.display_name}</strong><div className="muted">{assignment.user.pseudonym}</div></td><td>{assignment.pu_id}</td><td>{assignment.assigned_at.slice(0, 10)}</td><td><div className="inline-action"><input aria-label={`Revoke reason for ${assignment.user.display_name}`} placeholder="Revoke reason" value={reasons[assignment.id] ?? ""} onChange={(event) => setReasons({ ...reasons, [assignment.id]: event.target.value })} /><button className="danger compact" onClick={() => void revoke(assignment)}>Revoke</button></div><span className="warning">Also revokes the phone key and sessions.</span></td></tr>)}
      </tbody></table></div>
    </ConsoleLayout>
  );
}

function UploadsPage() {
  const [items, setItems] = useState<UploadSummary[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [puId, setPuId] = useState("");

  async function load() {
    const path = puId ? `/org/uploads?pu_id=${encodeURIComponent(puId)}` : "/org/uploads";
    const body = await apiRequest<{ items: UploadSummary[] }>(path);
    setItems(body.items);
  }
  useEffect(() => { void load().catch((caught) => setError(errorMessage(caught instanceof ApiError ? caught.code : "INTERNAL"))); }, []);

  return (
    <ConsoleLayout>
      <PageTitle title="Uploads" description="Review extraction results and integrity flags." />
      <ErrorBanner error={error} />
      <div className="filters"><input placeholder="Polling unit, e.g. SIM-00012" value={puId} onChange={(event) => setPuId(event.target.value)} /><button onClick={() => void load()}>Filter</button></div>
      <div className="table-card"><table><thead><tr><th>Unit</th><th>Uploader</th><th>Status</th><th>Late</th><th>Flags</th><th>Max severity</th><th></th></tr></thead><tbody>
        {items.map((upload) => <tr key={upload.id}><td><strong>{upload.pu_id}</strong></td><td>{upload.uploader}</td><td>{upload.status}</td><td>{upload.is_late ? "Yes" : "No"}</td><td>{upload.flag_count}</td><td>{upload.max_severity ?? "—"}</td><td><Link className="button compact" to={`/console/uploads/${upload.id}`}>View detail</Link></td></tr>)}
      </tbody></table></div>
    </ConsoleLayout>
  );
}

function UploadDetailPage() {
  const { id } = useParams();
  const [upload, setUpload] = useState<UploadDetail | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!id) return;
    void apiRequest<UploadDetail>(`/uploads/${id}`).then(setUpload).catch((caught) => setError(errorMessage(caught instanceof ApiError ? caught.code : "INTERNAL")));
  }, [id]);

  function imageUrl(url: string): string {
    if (/^https?:/.test(url)) return url;
    const origin = API_BASE.replace(/\/api\/v1\/?$/, "");
    return `${origin}${url}`;
  }

  return (
    <ConsoleLayout>
      <PageTitle title={upload ? `Upload ${upload.pu_id}` : "Upload detail"} description={upload ? `Received ${upload.server_received_at}` : undefined} />
      <ErrorBanner error={error} />
      {!upload ? <div className="loading">Loading upload…</div> : <div className="detail-layout">
        <section className="image-panel"><img src={imageUrl(upload.image_url)} alt={`Result sheet for ${upload.pu_id}`} /><div className="muted">Uploader: {upload.uploader}</div></section>
        <section>
          <div className="table-card"><table><thead><tr><th>Field</th><th>Read 1</th><th>Read 2</th><th>Words</th><th>Typed</th><th>Final</th><th>Confidence</th><th>Verified</th></tr></thead><tbody>
            {upload.fields.map((field) => <tr key={field.field}><td><strong>{field.field}</strong></td><td>{String(field.read1 ?? "—")}</td><td>{String(field.read2 ?? "—")}</td><td>{String(field.words ?? "—")}</td><td>{String(field.typed ?? "—")}</td><td>{String(field.final ?? "—")}</td><td>{field.confidence}</td><td>{field.verified ? "Yes" : "No"}</td></tr>)}
          </tbody></table></div>
          <h2 className="section-heading">Flags</h2>
          {upload.flags.length === 0 ? <div className="panel">No flags found.</div> : <div className="flag-list">{upload.flags.map((flag) => <article className="flag-card" key={flag.id}><div><span className={`severity ${flag.severity.toLowerCase()}`}>{flag.severity}</span><strong>{flag.check_code}</strong></div><p>{flag.explanation}</p>{flag.benign_causes.length > 0 && <><h3>Benign causes</h3><ul>{flag.benign_causes.map((cause) => <li key={cause}>{cause}</li>)}</ul></>}</article>)}</div>}
        </section>
      </div>}
    </ConsoleLayout>
  );
}

function ConsoleHome() {
  const { user } = useAuth();
  if (!user) return <Navigate to="/console/login" replace />;
  if (user.role === "PLATFORM_ADMIN") return <Navigate to="/console/platform/organisations" replace />;
  if (user.role === "ORG_ADMIN") return <Navigate to="/console/units" replace />;
  return <Navigate to="/console/login" replace />;
}

export function App() {
  return (
    <Routes>
      <Route path="/" element={<PublicUnitsPage />} />
      <Route path="/units/:puId" element={<PublicUnitReportPage />} />
      <Route path="/verify" element={<VerifyPage />} />
      <Route path="/about" element={<AboutPage />} />
      <Route path="/console/login" element={<LoginPage />} />
      <Route path="/console" element={<Guard roles={["PLATFORM_ADMIN", "ORG_ADMIN"]}><ConsoleHome /></Guard>} />
      <Route path="/console/platform/organisations" element={<Guard roles={["PLATFORM_ADMIN"]}><PlatformOrganisations /></Guard>} />
      <Route path="/console/platform/election" element={<Guard roles={["PLATFORM_ADMIN"]}><ElectionPage /></Guard>} />
      <Route path="/console/units" element={<Guard roles={["ORG_ADMIN"]}><UnitsPage /></Guard>} />
      <Route path="/console/invites" element={<Guard roles={["ORG_ADMIN"]}><InvitesPage /></Guard>} />
      <Route path="/console/approvals" element={<Guard roles={["ORG_ADMIN"]}><ApprovalsPage /></Guard>} />
      <Route path="/console/uploaders" element={<Guard roles={["ORG_ADMIN"]}><UploadersPage /></Guard>} />
      <Route path="/console/uploads" element={<Guard roles={["ORG_ADMIN"]}><UploadsPage /></Guard>} />
      <Route path="/console/uploads/:id" element={<Guard roles={["ORG_ADMIN"]}><UploadDetailPage /></Guard>} />
      <Route path="*" element={<Navigate to="/" replace />} />
    </Routes>
  );
}
