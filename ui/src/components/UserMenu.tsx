// The signed-in account in the navbar: an avatar that opens a small panel with
// the user's role, what that role may do, and Sign out. A disclosure, not an
// ARIA menu: it closes on Escape (focus returns to the avatar), on a click
// outside, and when focus leaves it.

import { type FocusEvent, useEffect, useId, useRef, useState } from "react";

import { useAuth } from "../auth";
import { Icon } from "./Icon";

export function UserMenu() {
  const { user, logout } = useAuth();
  const [open, setOpen] = useState(false);
  const root = useRef<HTMLDivElement>(null);
  const trigger = useRef<HTMLButtonElement>(null);
  const panelId = useId();

  useEffect(() => {
    if (!open) return;
    const onPointer = (event: PointerEvent) => {
      if (!root.current?.contains(event.target as Node)) setOpen(false);
    };
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        setOpen(false);
        trigger.current?.focus();
      }
    };
    document.addEventListener("pointerdown", onPointer);
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("pointerdown", onPointer);
      document.removeEventListener("keydown", onKey);
    };
  }, [open]);

  if (!user) return null;
  const admin = user.role === "admin";
  const initial = user.username.charAt(0).toUpperCase() || "?";
  const onBlur = (event: FocusEvent) => {
    if (!root.current?.contains(event.relatedTarget as Node | null)) setOpen(false);
  };

  return (
    <div className="user-menu" ref={root} onBlur={onBlur}>
      <button
        ref={trigger}
        type="button"
        className="user-trigger"
        aria-expanded={open}
        aria-controls={panelId}
        onClick={() => setOpen((o) => !o)}
      >
        <span className={`avatar ${admin ? "admin" : ""}`} aria-hidden="true">
          {initial}
        </span>
        <span className="user-id">
          {user.username}
          <small>{user.role}</small>
        </span>
        <span className="chevron" aria-hidden="true">
          <Icon name="chevron" size={16} />
        </span>
        <span className="visually-hidden">: account menu</span>
      </button>
      {open && (
        <div id={panelId} className="user-pop">
          <div className="user-card">
            <span className={`avatar ${admin ? "admin" : ""}`} aria-hidden="true">
              {initial}
            </span>
            <div>
              <strong>{user.username}</strong>
              <span className="muted">Signed in</span>
            </div>
            <span className={`badge ${admin ? "yellow" : ""}`}>{user.role}</span>
          </div>
          <p className="user-can">
            {admin
              ? "Can start crawls and retry jobs from the dead-letter queue."
              : "Can watch the dashboard and search. Admin actions are hidden."}
          </p>
          <hr />
          <button type="button" className="menu-item" onClick={logout}>
            <Icon name="logout" /> Sign out
          </button>
        </div>
      )}
    </div>
  );
}
