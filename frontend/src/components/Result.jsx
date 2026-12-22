import { lazy, Suspense, useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useCopy } from "../context/ToastContext.jsx";
import { compact, relativeTime } from "../lib/format.js";
import { downloadFile } from "../lib/files.js";
import { countLabel, normaliseListing } from "../lib/pagination.js";
import { ExternalLink } from "./common.jsx";
import { ActivityItem, PersonItem, WorkflowItem } from "./ListItems.jsx";
import ListPane from "./ListPane.jsx";
import { OverviewPane, RawPane, ReviewPane, StructurePane } from "./ReportPanes.jsx";
import Tabs, { TabPanel } from "./Tabs.jsx";

const FixPane = lazy(() => import("./FixPane.jsx"));

function firstTab(report) {
  const params = new URLSearchParams(location.search);
  if (params.get("tab") === "fix") {
    params.delete("tab");   // only once: the next analysis opens on its usual tab
    history.replaceState(null, "", `${location.pathname}${params.size ? `?${params}` : ""}`);
    return "fix";
  }
  return report.ai_ok ? "review" : "overview";
}

/** The analysed repository: header, then tabbed sections. Panes mount on first visit and stay mounted. */
export default function Result({ report, runId, onRerunWithAi, model }) {
  const f = report.facts;
  const repo = f.repository;
  const copy = useCopy();
  const [tab, setTab] = useState(() => firstTab(report));
  const [visited, setVisited] = useState(() => new Set([tab]));
  const [fixCount, setFixCount] = useState("");
  const title = useRef(null);
  const section = useRef(null);

  const selectTab = useCallback((id) => {
    setTab(id);
    setVisited((v) => (v.has(id) ? v : new Set(v).add(id)));
  }, []);

  // Each new analysis (even of the same repository) opens on its natural tab.
  const firstRun = useRef(true);
  useEffect(() => {
    if (!firstRun.current) selectTab(report.ai_ok ? "review" : "overview");
    firstRun.current = false;
    title.current?.focus({ preventScroll: true });
    section.current?.scrollIntoView({ block: "start" });
  }, [runId]);  // eslint-disable-line react-hooks/exhaustive-deps

  const activity = report.activity || {};
  const lists = useMemo(() => {
    const get = (kind) => normaliseListing(kind, activity[kind]);
    return { issues: get("issues"), pull_requests: get("pull_requests"), workflows: get("workflows"), contributors: get("contributors") };
  }, [report]);  // eslint-disable-line react-hooks/exhaustive-deps
  const topCommits = Math.max(1, ...lists.contributors.items.map((p) => p.commits || 0));
  const wait = !report.ai_ok && report.ai_wait?.seconds;
  const base = `https://github.com/${repo}`;

  const tabs = [
    { id: "overview", label: "Overview" },
    { id: "review", label: report.ai_ok ? "AI review" : wait ? "AI review (paused)" : "AI review (off)" },
    { id: "fix", label: "Fix with AI", count: fixCount },
    { id: "issues", label: "Issues", count: countLabel(lists.issues) },
    { id: "pulls", label: "Pull requests", count: countLabel(lists.pull_requests) },
    { id: "actions", label: "Actions", count: countLabel(lists.workflows) },
    { id: "people", label: "Contributors", count: countLabel(lists.contributors) },
    { id: "structure", label: "Structure" },
    { id: "raw", label: "Raw data" },
  ];
  const pane = (id, children) => (
    <TabPanel key={id} id={id} selected={tab === id}>{visited.has(id) || tab === id ? children : null}</TabPanel>
  );

  return (
    <section ref={section}>
      <header className="result-head panel">
        <div className="result-title">
          <h2 ref={title} tabIndex={-1}>{repo}</h2>
          <div className="badges">
            {f.primary_language && <span className="badge">{f.primary_language}</span>}
            {f.archived && <span className="badge warn">Archived</span>}
            {f.partial_tree && <span className="badge warn">Partial file list</span>}
            {report.cached && <span className="badge">Cached</span>}
          </div>
        </div>
        <p className="muted">{f.description || "No description provided."}</p>
        <div className="actions">
          <ExternalLink href={f.url || base}>Open on GitHub ↗</ExternalLink>
          <button type="button" className="ghost" onClick={() => copy(location.href, "Share link copied")}>Copy share link</button>
          <button type="button" className="ghost" onClick={() => downloadFile(`${repo.replace("/", "__")}.json`,
            JSON.stringify(report, null, 2), "application/json")}>Download JSON</button>
        </div>
        <dl className="stats">
          {[["Stars", compact(f.stars)], ["Forks", compact(f.forks)],
            ["Files", compact(f.files_seen) + (f.partial_tree ? "+" : "")], ["Test files", compact(f.possible_test_files)],
            ["Last push", relativeTime(f.last_push_utc)], ["License", f.license || "None"],
          ].map(([k, v]) => <div key={k}><dt>{k}</dt><dd>{v}</dd></div>)}
        </dl>
      </header>

      <Tabs tabs={tabs} selected={tab} onSelect={selectTab} label="Report sections" />

      {pane("overview", <OverviewPane facts={f} />)}
      {pane("review", <ReviewPane report={report} onRerun={onRerunWithAi} picked={model !== "auto"} />)}
      {/* Fix with AI always mounts: it restores a selection kept across GitHub sign-in. */}
      <TabPanel id="fix" selected={tab === "fix"}>
        <Suspense fallback={<p className="muted">Loading…</p>}>
          <FixPane repo={repo} model={model} onCount={setFixCount} onShowTab={selectTab} />
        </Suspense>
      </TabPanel>
      {pane("issues", <ListPane key={runId} repo={repo} kind="issues" first={lists.issues}
        title="Open issues" subtitle="Most recently updated first." noun="issues" empty="No open issues 🎉"
        links={[["New issue ↗", `${base}/issues/new`, true], ["View all ↗", `${base}/issues`]]}
        renderItem={(item) => <ActivityItem key={item.number} item={item} isPr={false} />} />)}
      {pane("pulls", <ListPane key={runId} repo={repo} kind="pull_requests" first={lists.pull_requests}
        title="Open pull requests" subtitle="Most recently updated first." noun="pull requests" empty="No open pull requests."
        links={[["Open a PR ↗", `${base}/compare`, true], ["View all ↗", `${base}/pulls`]]}
        renderItem={(item) => <ActivityItem key={item.number} item={item} isPr />} />)}
      {pane("actions", <ListPane key={runId} repo={repo} kind="workflows" first={lists.workflows}
        title="All workflows" subtitle="GitHub Actions workflows and the result of each one's latest run." noun="workflows"
        empty="No GitHub Actions workflows in this repository." links={[["Open Actions ↗", `${base}/actions`]]}
        renderItem={(item) => <WorkflowItem key={item.path || item.name} item={item} />} />)}
      {pane("people", <ListPane key={runId} repo={repo} kind="contributors" first={lists.contributors} listClass="people"
        title="Contributors" subtitle="Ranked by commits on the default branch. Bars compare with the top contributor."
        noun="contributors" empty="No contributors listed." links={[["View all ↗", `${base}/graphs/contributors`]]}
        renderItem={(item) => <PersonItem key={item.login} item={item} topCommits={topCommits} />} />)}
      {pane("structure", <StructurePane facts={f} />)}
      {pane("raw", <RawPane report={report} />)}
    </section>
  );
}
