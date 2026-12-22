import { useEffect, useRef, useState } from "react";
import { useApp } from "../context/AppContext.jsx";
import { navigate } from "../hooks/useRoute.js";
import { Avatar } from "./common.jsx";
import {
  ChevronIcon, CodeIcon, ExternalIcon, GaugeIcon, GearIcon, GitHubIcon, PullsIcon, SignOutIcon, UserIcon,
} from "./Icons.jsx";

export default function TopBar() {
  const { account } = useApp();
  const home = (e) => {
    if (e.metaKey || e.ctrlKey || e.shiftKey) return;
    e.preventDefault();
    navigate("/");
  };
  return (
    <nav className="topbar">
      <a className="brand" href="/" onClick={home}>
        <span className="logo" aria-hidden="true" />
        Repo Analyser
      </a>
      <div className="top-right">
        <a className="toplink" href="/api/docs" title="Interactive API documentation"><CodeIcon />API</a>
        <span className="top-divider" aria-hidden="true" />
        <div className="account">
          {account.signed_in && account.user ? <ProfileMenu user={account.user} />
            : account.sign_in_available ? <SignInButton /> : null}
        </div>
      </div>
    </nav>
  );
}

function SignInButton() {
  const { signIn } = useApp();
  return (
    <a className="ghost signin-btn" href="/auth/login" onClick={(e) => { e.preventDefault(); signIn(); }}>
      <GitHubIcon /> Sign in
    </a>
  );
}

function ProfileMenu({ user }) {
  const { signOut } = useApp();
  const [open, setOpen] = useState(false);
  const [signingOut, setSigningOut] = useState(false);
  const focusFirst = useRef(false);
  const button = useRef(null);
  const menu = useRef(null);

  const items = () => [...menu.current.querySelectorAll(".menu-item:not([disabled])")];
  const show = (withKeyboard) => { focusFirst.current = withKeyboard; setOpen(true); };
  const close = () => setOpen(false);

  useEffect(() => {
    if (!open) return undefined;
    if (focusFirst.current) items()[0]?.focus();
    const onOutside = (e) => {
      if (!menu.current.contains(e.target) && !button.current.contains(e.target)) close();
    };
    const onKey = (e) => {
      if (e.key === "Escape") { close(); button.current.focus(); return; }
      if (!menu.current.contains(document.activeElement) && e.key !== "ArrowDown" && e.key !== "ArrowUp") return;
      const list = items();
      const i = list.indexOf(document.activeElement);
      const move = { ArrowDown: (i + 1) % list.length, ArrowUp: (i - 1 + list.length) % list.length, Home: 0, End: list.length - 1 }[e.key];
      if (move !== undefined) { e.preventDefault(); list[move].focus(); }
      else if (e.key === "Tab") close();
    };
    document.addEventListener("pointerdown", onOutside);
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("pointerdown", onOutside);
      document.removeEventListener("keydown", onKey);
    };
  }, [open]);

  const go = (path) => (e) => {
    if (e.metaKey || e.ctrlKey || e.shiftKey) return;
    e.preventDefault();
    close();
    navigate(path);
  };
  const login = encodeURIComponent(user.login);
  const pulls = `https://github.com/pulls?q=${encodeURIComponent(`is:pr author:${user.login} head:repo-analyser`)}`;

  return (
    <>
      <button type="button" ref={button} className="profile-btn" aria-haspopup="menu" aria-expanded={open}
              aria-controls="profile-menu" title={`Signed in as ${user.login}`}
              onClick={(e) => (open ? close() : show(e.detail === 0))}
              onKeyDown={(e) => {
                if ((e.key === "ArrowDown" || e.key === "ArrowUp") && !open) { e.preventDefault(); e.stopPropagation(); show(true); }
              }}>
        <Avatar user={user} /><span className="who">{user.login}</span><ChevronIcon />
      </button>
      <div className="menu" id="profile-menu" ref={menu} role="menu" aria-label="Account" hidden={!open}>
        <div className="menu-head">
          <Avatar user={user} large />
          <div className="names"><strong>{user.name || user.login}</strong><span>@{user.login}</span></div>
        </div>
        <hr />
        <a className="menu-item" role="menuitem" href="/settings/usage" onClick={go("/settings/usage")}><GaugeIcon />Usage &amp; limits</a>
        <a className="menu-item" role="menuitem" href="/settings/account" onClick={go("/settings/account")}><GearIcon />Settings</a>
        <hr />
        <a className="menu-item" role="menuitem" href={`https://github.com/${login}`} target="_blank" rel="noopener noreferrer" onClick={close}>
          <UserIcon />Your GitHub profile<ExternalIcon />
        </a>
        <a className="menu-item" role="menuitem" href={pulls} target="_blank" rel="noopener noreferrer" onClick={close}>
          <PullsIcon />Your fix pull requests<ExternalIcon />
        </a>
        <hr />
        <button type="button" className="menu-item danger" role="menuitem" disabled={signingOut}
                onClick={async () => { setSigningOut(true); await signOut(); }}>
          <SignOutIcon />{signingOut ? "Signing out…" : "Sign out"}
        </button>
      </div>
    </>
  );
}
