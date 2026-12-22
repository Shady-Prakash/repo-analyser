import { useApp } from "../context/AppContext.jsx";
import { navigate, useRoute } from "../hooks/useRoute.js";
import { Avatar, ExternalLink } from "../components/common.jsx";
import { GaugeIcon, GitHubIcon, SignOutIcon, UserIcon } from "../components/Icons.jsx";
import UsagePanel from "../components/UsagePanel.jsx";

const SECTIONS = [
  { id: "usage", label: "Usage", icon: GaugeIcon },
  { id: "account", label: "Account", icon: UserIcon },
];

/** Settings, like the ones in Claude or ChatGPT: a side menu and one section at a time. */
export default function SettingsPage() {
  const { account } = useApp();
  const path = useRoute();
  const section = SECTIONS.find((s) => path === `/settings/${s.id}`)?.id || "usage";

  if (!account.loaded) return <section className="panel settings-empty"><p className="muted">Loading…</p></section>;
  if (!account.signed_in) return <SignedOut available={account.sign_in_available} />;

  return (
    <div className="settings">
      <aside className="settings-nav" aria-label="Settings">
        <h1>Settings</h1>
        <nav>
          {SECTIONS.map(({ id, label, icon: Icon }) => (
            <a key={id} href={`/settings/${id}`} aria-current={section === id ? "page" : undefined}
               onClick={(e) => { if (e.metaKey || e.ctrlKey) return; e.preventDefault(); navigate(`/settings/${id}`); }}>
              <Icon />{label}
            </a>
          ))}
        </nav>
      </aside>
      <div className="settings-body">
        {section === "usage" ? <UsagePanel /> : <AccountPanel user={account.user} />}
      </div>
    </div>
  );
}

function SignedOut({ available }) {
  const { signIn } = useApp();
  return (
    <section className="panel settings-empty">
      <GaugeIcon />
      <h1>Usage &amp; limits</h1>
      <p className="muted">Sign in with GitHub to see how much of each AI model's daily allowance is used and what's left.</p>
      {available
        ? <button type="button" className="primary" onClick={signIn}><GitHubIcon /> Sign in with GitHub</button>
        : <p className="notice">GitHub sign-in isn't set up on this server.</p>}
    </section>
  );
}

function AccountPanel({ user }) {
  const { signOut } = useApp();
  return (
    <section className="panel settings-card">
      <header className="settings-head">
        <div>
          <h2>Account</h2>
          <p className="muted small">You're signed in with GitHub. Repo Analyser only asks for access to public repositories.</p>
        </div>
      </header>
      <div className="account-row">
        <Avatar user={user} large />
        <div>
          <strong>{user.name || user.login}</strong>
          <span className="muted">@{user.login}</span>
        </div>
        <ExternalLink href={`https://github.com/${encodeURIComponent(user.login)}`}>GitHub profile ↗</ExternalLink>
      </div>
      <dl className="kv">
        <dt>Permission</dt><dd><code>public_repo</code>: open pull requests and forks on public repositories</dd>
        <dt>Session</dt><dd>Lasts 8 hours on this browser. Signing out ends it straight away.</dd>
      </dl>
      <div className="actions">
        <button type="button" className="ghost danger-btn" onClick={signOut}><SignOutIcon />Sign out</button>
      </div>
    </section>
  );
}
