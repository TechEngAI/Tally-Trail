import { useEffect, useMemo, useState, type ReactNode } from "react";
import { Link, NavLink, useParams } from "react-router-dom";
import { publicRequest, PublicApiError } from "../api/client";
import type {
  Election,
  MerkleRoot,
  PublicUnit,
  PublicUnitReport,
  PublicUnitStatus,
  PublicUnitsPage as PublicUnitsResponse,
  ServerKey,
} from "../api/types";
import "../public/public.css";

const STATUS_LABELS: Record<PublicUnitStatus, string> = {
  OPEN: "Open",
  CONSISTENT_OBSERVED: "Consistent, observed",
  CONSISTENT_NOT_OBSERVED: "Consistent, not observed",
  DISCREPANCY: "Discrepancy",
  SINGLE_SOURCE: "Single source",
};

export function StatusBadge({ status }: { status: PublicUnitStatus }) {
  const icons: Record<PublicUnitStatus, string> = {
    OPEN: "○",
    CONSISTENT_OBSERVED: "✓",
    CONSISTENT_NOT_OBSERVED: "✓",
    DISCREPANCY: "!",
    SINGLE_SOURCE: "1",
  };
  return (
    <span className={`public-status public-status-${status.toLowerCase()}`}>
      <span aria-hidden="true">{icons[status]}</span> {STATUS_LABELS[status]}
    </span>
  );
}

function PublicLayout({ children }: { children: ReactNode }) {
  const [election, setElection] = useState<Election | null>(null);
  const [error, setError] = useState<string | null>(null);

  async function loadElection() {
    setError(null);
    try {
      setElection(await publicRequest<Election>("/elections/current"));
    } catch (caught) {
      setElection(null);
      setError(caught instanceof PublicApiError ? caught.message : "Election information is unavailable.");
    }
  }

  useEffect(() => {
    void loadElection();
  }, []);

  return (
    <div className="public-app">
      <header className="public-header">
        <div className="public-header-inner">
          <Link className="public-wordmark" to="/">TallyTrail</Link>
          <nav className="public-nav" aria-label="Public navigation">
            <NavLink to="/">Units</NavLink>
            <NavLink to="/verify">Verify</NavLink>
            <NavLink to="/about">About</NavLink>
          </nav>
        </div>
        <div className="public-election">
          {election ? <><strong>{election.name}</strong><span>Phase: {election.phase}</span></> : error ? <span>{error}</span> : <span>Loading election…</span>}
        </div>
      </header>
      <main className="public-main">{children}</main>
      <footer className="public-footer">
        Synthetic demonstration data. Not an official INEC system.
      </footer>
    </div>
  );
}

function LoadingState({ label }: { label: string }) {
  return <div className="public-state" role="status">{label}</div>;
}

function ErrorState({ message, retry }: { message: string; retry: () => void }) {
  return (
    <div className="public-state public-error" role="alert">
      <p>{message}</p>
      <button type="button" onClick={retry}>Retry</button>
    </div>
  );
}

export function PublicUnitsPage() {
  const [items, setItems] = useState<PublicUnit[]>([]);
  const [cursor, setCursor] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [loadingMore, setLoadingMore] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [filters, setFilters] = useState({ state: "", lga: "", ward: "", status: "" });

  async function load(reset = true) {
    if (reset) setLoading(true);
    else setLoadingMore(true);
    setError(null);
    const params = new URLSearchParams({ limit: "50" });
    if (filters.state) params.set("state", filters.state);
    if (filters.lga) params.set("lga", filters.lga);
    if (filters.ward) params.set("ward", filters.ward);
    if (filters.status) params.set("status", filters.status);
    if (!reset && cursor) params.set("cursor", cursor);
    try {
      const body = await publicRequest<PublicUnitsResponse>(`/public/units?${params}`);
      setItems((current) => reset ? body.items : [...current, ...body.items]);
      setCursor(body.next_cursor);
    } catch (caught) {
      setError(caught instanceof PublicApiError ? caught.message : "Units could not be loaded.");
    } finally {
      setLoading(false);
      setLoadingMore(false);
    }
  }

  useEffect(() => {
    void load(true);
  }, []);

  useEffect(() => {
    if (document.visibilityState === "hidden") return;
    const interval = window.setInterval(() => {
      if (document.visibilityState === "visible") void load(true);
    }, 15000);
    return () => window.clearInterval(interval);
  }, [filters]);

  const states = useMemo(() => [...new Set(items.map((item) => item.state))].sort(), [items]);
  const lgas = useMemo(() => [...new Set(items.filter((item) => !filters.state || item.state === filters.state).map((item) => item.lga))].sort(), [items, filters.state]);
  const wards = useMemo(() => [...new Set(items.filter((item) => (!filters.state || item.state === filters.state) && (!filters.lga || item.lga === filters.lga)).map((item) => item.ward))].sort(), [items, filters.state, filters.lga]);

  const summary = useMemo(() => ({
    copies: items.filter((item) => Object.values(item.copies).some((count) => count > 0)).length,
    revealed: items.filter((item) => item.revealed).length,
    consistent: items.filter((item) => item.status === "CONSISTENT_OBSERVED" || item.status === "CONSISTENT_NOT_OBSERVED").length,
    discrepancy: items.filter((item) => item.status === "DISCREPANCY").length,
    sealed: items.filter((item) => !item.revealed).length,
  }), [items]);

  function applyFilters() {
    setCursor(null);
    void load(true);
  }

  return (
    <PublicLayout>
      <div className="public-page-heading">
        <p className="public-eyebrow">Public evidence</p>
        <h1>Polling units</h1>
      </div>
      <section className="public-summary" aria-label="Summary for current units">
        <div><strong>{summary.copies}</strong><span>Units with copies</span></div>
        <div><strong>{summary.revealed}</strong><span>Revealed</span></div>
        <div><strong>{summary.consistent}</strong><span>Consistent</span></div>
        <div><strong>{summary.discrepancy}</strong><span>Discrepancy</span></div>
        <div><strong>{summary.sealed}</strong><span>Sealed</span></div>
      </section>
      <form className="public-filter-bar" onSubmit={(event) => { event.preventDefault(); applyFilters(); }}>
        <label>State<select value={filters.state} onChange={(event) => setFilters({ ...filters, state: event.target.value, lga: "", ward: "" })}><option value="">All states</option>{states.map((state) => <option key={state}>{state}</option>)}</select></label>
        <label>LGA<select value={filters.lga} onChange={(event) => setFilters({ ...filters, lga: event.target.value, ward: "" })}><option value="">All LGAs</option>{lgas.map((lga) => <option key={lga}>{lga}</option>)}</select></label>
        <label>Ward<select value={filters.ward} onChange={(event) => setFilters({ ...filters, ward: event.target.value })}><option value="">All wards</option>{wards.map((ward) => <option key={ward}>{ward}</option>)}</select></label>
        <label>Status<select value={filters.status} onChange={(event) => setFilters({ ...filters, status: event.target.value })}><option value="">All statuses</option>{Object.entries(STATUS_LABELS).map(([value, label]) => <option value={value} key={value}>{label}</option>)}</select></label>
        <button type="submit">Apply filters</button>
      </form>
      {loading && <LoadingState label="Loading polling units…" />}
      {!loading && error && <ErrorState message={error} retry={() => void load(true)} />}
      {!loading && !error && items.length === 0 && <div className="public-state">No polling units match these filters.</div>}
      {!loading && !error && items.length > 0 && (
        <section className="public-unit-list">
          {items.map((unit) => (
            <Link className="public-unit-card" to={`/units/${unit.pu_id}`} key={unit.pu_id}>
              <div className="public-unit-heading">
                <div><span className="public-unit-code">{unit.pu_id}</span><h2>{unit.ward}</h2><p>{unit.lga}, {unit.state}</p></div>
                <StatusBadge status={unit.status} />
              </div>
              <div className="public-copies">
                <span><strong>{unit.copies.INEC}</strong> INEC</span>
                <span><strong>{unit.copies.PARTY}</strong> Party</span>
                <span><strong>{unit.copies.OBSERVER}</strong> Observer</span>
                <span><strong>{unit.copies.IREV_MOCK}</strong> IReV</span>
              </div>
              <div className="public-unit-meta">
                {!unit.revealed ? <span>Sealed until the unit closes</span> : <span>{unit.witness_count ?? 0} sides agree</span>}
                {unit.flag_count !== null && <span>{unit.flag_count} flags</span>}
              </div>
            </Link>
          ))}
          {cursor && <button className="public-load-more" type="button" disabled={loadingMore} onClick={() => void load(false)}>{loadingMore ? "Loading…" : "Load more"}</button>}
        </section>
      )}
    </PublicLayout>
  );
}

const FIELD_LABELS: Record<string, string> = {
  accredited: "Accredited",
  registered: "Registered",
  votes_A: "Votes for party A",
  votes_B: "Votes for party B",
  votes_C: "Votes for party C",
  votes_D: "Votes for party D",
  votes_E: "Votes for party E",
  rejected: "Rejected",
  total_valid: "Total valid",
  total_cast: "Total cast",
};

export function ComparisonTable({ report }: { report: PublicUnitReport }) {
  const fieldNames = useMemo(() => {
    const preferred = ["registered", "accredited", "votes_A", "votes_B", "votes_C", "votes_D", "votes_E", "rejected", "total_valid", "total_cast"];
    const found = new Set(report.copies.flatMap((copy) => Object.keys(copy.fields)));
    return preferred.filter((field) => found.has(field)).concat([...found].filter((field) => !preferred.includes(field)).sort());
  }, [report.copies]);
  const differingFields = new Set(report.differences.map((difference) => difference.field));

  return (
    <div className="public-table-wrap">
      <table className="public-comparison">
        <thead><tr><th scope="col">Field</th>{report.copies.map((copy) => <th scope="col" key={copy.label}>{copy.label}{copy.is_late && <span className="late-label">Late copy</span>}</th>)}</tr></thead>
        <tbody>{fieldNames.map((field) => <tr key={field}>
          <th scope="row">{FIELD_LABELS[field] ?? field}</th>
          {report.copies.map((copy) => {
            const data = copy.fields[field];
            if (!data) return <td key={copy.label} className="public-unverified">Not provided</td>;
            if (!data.verified) return <td key={copy.label} className="public-unverified" title="Unverified: OCR or arithmetic confidence did not verify this value">{String(data.value)} <span>unverified</span></td>;
            if (differingFields.has(field)) return <td key={copy.label} className="public-difference" title="Different values are shown across copies"><span aria-hidden="true">! </span>{String(data.value)} <span className="sr-only">Difference</span></td>;
            return <td key={copy.label}>{String(data.value)}</td>;
          })}
        </tr>)}</tbody>
      </table>
    </div>
  );
}

export function PublicUnitReportPage() {
  const { puId } = useParams();
  const [report, setReport] = useState<PublicUnitReport | null>(null);
  const [sealedUnit, setSealedUnit] = useState<PublicUnit | null>(null);
  const [sealed, setSealed] = useState(false);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  async function load() {
    if (!puId) return;
    setLoading(true);
    setError(null);
    setSealed(false);
    try {
      setReport(await publicRequest<PublicUnitReport>(`/public/units/${encodeURIComponent(puId)}/report`));
    } catch (caught) {
      if (caught instanceof PublicApiError && caught.code === "NOT_REVEALED") {
        setSealed(true);
        try {
          const units = await publicRequest<PublicUnitsResponse>(`/public/units?limit=200`);
          setSealedUnit(units.items.find((unit) => unit.pu_id === puId) ?? null);
        } catch {
          setSealedUnit(null);
        }
      } else {
        setError(caught instanceof PublicApiError ? caught.message : "The unit report could not be loaded.");
      }
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    void load();
  }, [puId]);

  return (
    <PublicLayout>
      {loading && <LoadingState label="Loading unit report…" />}
      {!loading && error && <ErrorState message={error} retry={() => void load()} />}
      {!loading && sealed && <section className="public-sealed">
        <div className="public-sealed-icon" aria-hidden="true">○</div>
        <p className="public-eyebrow">Sealed unit</p>
        <h1>{puId}</h1>
        <p>This unit has not been revealed yet.</p>
        {sealedUnit && <div className="public-copies public-sealed-copies"><span><strong>{sealedUnit.copies.INEC}</strong> INEC</span><span><strong>{sealedUnit.copies.PARTY}</strong> Party</span><span><strong>{sealedUnit.copies.OBSERVER}</strong> Observer</span><span><strong>{sealedUnit.copies.IREV_MOCK}</strong> IReV</span></div>}
        <Link className="public-back" to="/">Back to polling units</Link>
      </section>}
      {!loading && !error && !sealed && report && (
        <article className="public-report">
          <header className="public-report-header">
            <div><p className="public-eyebrow">{report.unit.ward}, {report.unit.lga}</p><h1>{report.unit.pu_id}</h1><p>{report.unit.state}</p></div>
            <StatusBadge status={report.status} />
          </header>
          <p className="public-witness">{report.witness.count} independent sides agree: {report.witness.agreeing_roles.join(", ")}.</p>
          {report.revealed_automatically && <p className="public-note">This unit was revealed automatically after the reveal delay.</p>}
          <h2>Copy comparison</h2>
          <ComparisonTable report={report} />
          <h2>Flags</h2>
          {report.flags.length === 0 ? <div className="public-empty-panel">No flags were recorded for this report.</div> : <div className="public-flag-list">{report.flags.map((flag, index) => <article className="public-flag" key={`${flag.check_code}-${index}`}>
            <h3>{flag.check_code}</h3>
            {flag.benign_causes.length > 0 && <><p className="public-possible">Possible ordinary causes</p><ul>{flag.benign_causes.map((cause) => <li key={cause}>{cause}</li>)}</ul></>}
            <p>{flag.explanation}</p>
            <span className={`public-severity public-severity-${flag.severity.toLowerCase()}`}>{flag.severity} severity</span>
          </article>)}</div>}
          <aside className="public-evidence">
            <h2>Evidence</h2>
            <p>Ledger sequence: {report.evidence.ledger_from_seq}–{report.evidence.ledger_to_seq}</p>
            <p>Merkle root ID: <Link to="/verify">#{report.evidence.merkle_root_id}</Link></p>
            <h3>How to check this yourself</h3>
            <p>Download the evidence bundle and run the TallyTrail offline verifier once BE-18 provides the public verification command.</p>
          </aside>
        </article>
      )}
    </PublicLayout>
  );
}

export function VerifyPage() {
  const [key, setKey] = useState<ServerKey | null>(null);
  const [roots, setRoots] = useState<MerkleRoot[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [copied, setCopied] = useState(false);

  async function load() {
    setLoading(true);
    setError(null);
    try {
      const [keyBody, rootBody] = await Promise.all([
        publicRequest<ServerKey>("/public/server-key"),
        publicRequest<{ items: MerkleRoot[]; next_cursor: string | null }>("/public/merkle-roots"),
      ]);
      setKey(keyBody);
      setRoots(rootBody.items);
    } catch (caught) {
      setError(caught instanceof PublicApiError ? caught.message : "Verification information could not be loaded.");
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => { void load(); }, []);

  async function copyKey() {
    if (!key) return;
    await navigator.clipboard?.writeText(key.public_key);
    setCopied(true);
  }

  return (
    <PublicLayout>
      <div className="public-page-heading"><p className="public-eyebrow">Evidence</p><h1>Verify evidence</h1></div>
      {loading && <LoadingState label="Loading verification records…" />}
      {!loading && error && <ErrorState message={error} retry={() => void load()} />}
      {!loading && !error && <>
        <section className="public-panel">
          <h2>Server public key</h2>
          {key && <><p><strong>{key.key_id}</strong> · {key.algorithm}</p><code className="public-key">{key.public_key}</code><button type="button" onClick={() => void copyKey()}>{copied ? "Copied" : "Copy public key"}</button></>}
        </section>
        <section className="public-panel">
          <h2>Merkle roots</h2>
          {roots.length === 0 ? <p>No published roots are available.</p> : <div className="public-table-wrap"><table className="public-roots"><thead><tr><th>ID</th><th>Ledger range</th><th>Root</th><th>Published</th><th>Anchor</th></tr></thead><tbody>{roots.map((root) => <tr key={root.id}><td>{root.id}</td><td>{root.from_seq}–{root.to_seq}</td><td><code title={root.root}>{root.root.slice(0, 16)}…</code></td><td>{root.published_at}</td><td>{root.anchor_url ? <a href={root.anchor_url} target="_blank" rel="noreferrer">View anchor</a> : "Not anchored"}</td></tr>)}</tbody></table></div>}
        </section>
        <section className="public-panel">
          <h2>Check a bundle yourself</h2>
          <ol>
            <li>Download an evidence bundle from the organisation console when exports are available.</li>
            <li>Save the matching server public key shown above.</li>
            <li>Run the TallyTrail offline verification command.</li>
          </ol>
          <p className="public-todo"><strong>TODO:</strong> BE-18 must define the exact <code>verify</code> command and bundle layout.</p>
        </section>
      </>}
    </PublicLayout>
  );
}

export function AboutPage() {
  return (
    <PublicLayout>
      <article className="public-about">
        <p className="public-eyebrow">Synthetic demonstration</p>
        <h1>What TallyTrail does</h1>
        <p>TallyTrail compares independent copies of each polling unit's result sheet and explains arithmetic or cross-copy discrepancies in plain language.</p>
        <h2>Rival witnesses</h2>
        <p>A unit's figures are trusted only when independent sides with opposite interests agree.</p>
        <p>Sealed submissions prevent organisations from seeing another organisation's figures before the unit is revealed.</p>
        <p>Signed receipts and public evidence records let people inspect disagreements without relying on any single office.</p>
        <h2>What it does not do</h2>
        <ul><li>Declare results or predict winners.</li><li>Show totals by party across units.</li><li>Accuse any person or organisation of fraud.</li><li>Replace IReV, BVAS or Nigeria's legal collation process.</li></ul>
        <h2>Open limitations</h2>
        <ul>
          <li>A hash proves an image has not changed since signing, not that the paper was genuine.</li>
          <li>If every witness at a unit colludes on the same false sheet, all copies agree and no discrepancy is flagged.</li>
          <li>Observers sample units and may not hold a copy for every unit.</li>
          <li>Generated sheet images are easier to read than real handwriting or phone photographs.</li>
          <li>Legal admissibility has not been assessed.</li>
        </ul>
        <p className="public-data-note">All data is synthetic. TallyTrail is not an official INEC system.</p>
      </article>
    </PublicLayout>
  );
}
