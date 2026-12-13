// Injected into every page the recorder opens: a drawn mouse pointer (a
// headless browser has none), a spotlight that highlights what the narration
// is about, and a terminal panel that shows the real output of the commands
// the video runs. Nothing here changes the page itself.
(() => {
  if (window.__stage) return;
  const S = (window.__stage = {});
  let root, cur, box, label, term, termBody, termTitle, line;

  const CSS = `
    #__stage { position: fixed; inset: 0; z-index: 2147483647; pointer-events: none;
      font-family: "Segoe UI", system-ui, sans-serif; }
    #__stage .st-box { position: fixed; border: 3px solid #ffb300; border-radius: 12px; opacity: 0;
      box-shadow: 0 0 0 9999px rgba(12,18,48,.34), 0 0 22px 5px rgba(255,179,0,.6);
      transition: left .45s cubic-bezier(.645,.045,.355,1), top .45s cubic-bezier(.645,.045,.355,1),
        width .45s cubic-bezier(.645,.045,.355,1), height .45s cubic-bezier(.645,.045,.355,1),
        opacity .3s ease; }
    #__stage .st-box.on { opacity: 1; }
    #__stage .st-box.ring { box-shadow: 0 0 22px 5px rgba(255,179,0,.6); }
    #__stage .st-label { position: absolute; left: -3px; top: -31px; background: #ffb300; color: #18203c;
      font: 700 14px/1 "Segoe UI", system-ui, sans-serif; padding: 6px 10px; border-radius: 8px;
      white-space: nowrap; }
    #__stage .st-label.below { top: auto; bottom: -31px; }
    #__stage .st-label:empty { display: none; }
    #__stage .st-cur { position: fixed; left: 0; top: 0; width: 26px; height: 26px;
      transition: transform .65s cubic-bezier(.645,.045,.355,1);
      filter: drop-shadow(0 2px 3px rgba(0,0,0,.45)); }
    #__stage .st-rip { position: fixed; width: 44px; height: 44px; margin: -22px 0 0 -22px;
      border-radius: 50%; border: 3px solid #ffb300; background: rgba(255,179,0,.25);
      animation: st-rip .55s cubic-bezier(.215,.61,.355,1) forwards; }
    @keyframes st-rip { from { transform: scale(.2); opacity: 1; } to { transform: scale(1.5); opacity: 0; } }
    #__stage .st-term { position: fixed; right: 22px; bottom: 18px; width: 860px; height: 212px;
      display: none; flex-direction: column; background: #0d1226; color: #d7e0ff; border-radius: 12px;
      border: 1px solid #2a3566; box-shadow: 0 18px 50px -10px rgba(0,0,0,.6); overflow: hidden;
      font: 13.5px/1.5 Consolas, "Cascadia Mono", monospace; }
    #__stage .st-term.on { display: flex; }
    #__stage .st-term.full { inset: 26px; width: auto; height: auto; font-size: 16.5px; }
    #__stage .st-term header { display: flex; align-items: center; gap: 7px; padding: 8px 12px;
      background: #171e40; color: #9aa7d8; border: 0; margin: 0; position: static; font: 600 12.5px "Segoe UI", system-ui, sans-serif; }
    #__stage .st-term header i { width: 11px; height: 11px; border-radius: 50%; background: #ff5f57; }
    #__stage .st-term header i:nth-child(2) { background: #febc2e; }
    #__stage .st-term header i:nth-child(3) { background: #28c840; margin-right: 8px; }
    #__stage .st-term pre { flex: 1; margin: 0; padding: 10px 14px; overflow: hidden; white-space: pre-wrap;
      word-break: break-word; font: inherit; background: #0d1226; color: #d7e0ff; border: 0;
      border-radius: 0; box-shadow: none; }
    #__stage .st-term pre div { background: none; }
    #__stage .st-term .p { color: #6fe6ff; }
    #__stage .st-term .cmd { color: #fff; font-weight: 600; }
    #__stage .st-term .ok { color: #5ee6a0; font-weight: 600; }
    #__stage .st-term .hot { color: #ffd564; font-weight: 600; }
    #__stage .st-term .dim { color: #7f8bb0; }
  `;

  function ensure() {
    if (root && document.documentElement.contains(root)) return true;
    if (!document.documentElement) return false;
    root = document.createElement("div");
    root.id = "__stage";
    root.setAttribute("aria-hidden", "true");
    root.innerHTML =
      `<style>${CSS}</style><div class="st-box"><span class="st-label"></span></div>` +
      `<div class="st-term"><header><i></i><i></i><i></i><span class="st-title"></span></header><pre></pre></div>` +
      `<svg class="st-cur" viewBox="0 0 26 26"><path d="M4 2l17 9.5-7.2 1.9 4.6 8-3.2 1.8-4.6-8L5.4 20z" ` +
      `fill="#18203c" stroke="#fff" stroke-width="1.6" stroke-linejoin="round"/></svg>`;
    document.documentElement.appendChild(root);
    box = root.querySelector(".st-box");
    label = root.querySelector(".st-label");
    cur = root.querySelector(".st-cur");
    term = root.querySelector(".st-term");
    termBody = term.querySelector("pre");
    termTitle = term.querySelector(".st-title");
    let at = { x: innerWidth / 2, y: innerHeight / 2 };
    try {
      at = JSON.parse(sessionStorage.getItem("__stage_cur")) || at;
    } catch {
      /* a page without storage keeps the centre */
    }
    cur.style.transition = "none";
    cur.style.transform = `translate(${at.x}px, ${at.y}px)`;
    return true;
  }

  S.cursor = (x, y, ms = 650) => {
    if (!ensure()) return;
    cur.style.transition = `transform ${ms}ms cubic-bezier(.645,.045,.355,1)`;
    cur.style.transform = `translate(${x}px, ${y}px)`;
    try {
      sessionStorage.setItem("__stage_cur", JSON.stringify({ x, y }));
    } catch {
      /* ignore */
    }
  };

  S.ripple = (x, y) => {
    if (!ensure()) return;
    const r = document.createElement("div");
    r.className = "st-rip";
    r.style.left = `${x}px`;
    r.style.top = `${y}px`;
    root.appendChild(r);
    setTimeout(() => r.remove(), 700);
  };

  S.highlight = (rect, text = "", ring = false) => {
    if (!ensure()) return;
    if (!rect) {
      box.classList.remove("on");
      return;
    }
    box.classList.toggle("ring", ring);
    box.style.left = `${rect.x}px`;
    box.style.top = `${rect.y}px`;
    box.style.width = `${rect.w}px`;
    box.style.height = `${rect.h}px`;
    label.textContent = text;
    label.classList.toggle("below", rect.y < 44);
    box.classList.add("on");
  };

  // Follow elements frame by frame: the Ask page scrolls itself while steps arrive.
  let tracked = null;
  function follow() {
    if (!tracked) return;
    const live = tracked.els.filter((e) => e.isConnected);
    if (live.length) {
      const r = live.map((e) => e.getBoundingClientRect());
      const pad = tracked.pad;
      const x0 = Math.max(4, Math.min(...r.map((b) => b.left)) - pad);
      const y0 = Math.max(4, Math.min(...r.map((b) => b.top)) - pad);
      const x1 = Math.min(innerWidth - 4, Math.max(...r.map((b) => b.right)) + pad);
      const y1 = Math.min(innerHeight - 4, Math.max(...r.map((b) => b.bottom)) + pad);
      box.style.left = `${x0}px`;
      box.style.top = `${y0}px`;
      box.style.width = `${Math.max(0, x1 - x0)}px`;
      box.style.height = `${Math.max(0, y1 - y0)}px`;
      label.classList.toggle("below", y0 < 44);
      const gone = Math.max(...r.map((b) => b.bottom)) < 70 || Math.min(...r.map((b) => b.top)) > innerHeight - 20;
      box.style.visibility = gone ? "hidden" : "visible";
      if (performance.now() - tracked.since > 520) box.style.transition = "opacity .3s ease";
    }
    requestAnimationFrame(follow);
  }

  S.track = (els, text = "", ring = false, pad = 8) => {
    if (!ensure()) return;
    const fresh = !tracked;
    box.style.transition = "";
    box.classList.toggle("ring", ring);
    label.textContent = text;
    tracked = { els, pad, since: performance.now() };
    box.classList.add("on");
    if (fresh) requestAnimationFrame(follow);
  };

  S.untrack = () => {
    tracked = null;
    if (ensure()) box.classList.remove("on");
  };

  S.term = {
    open(title, full = false) {
      if (!ensure()) return;
      termTitle.textContent = title;
      termBody.textContent = "";
      term.classList.toggle("full", full);
      term.classList.add("on");
    },
    close() {
      if (ensure()) term.classList.remove("on");
    },
    prompt(text) {
      if (!ensure()) return;
      line = document.createElement("div");
      line.innerHTML = `<span class="p"></span><span class="cmd"></span>`;
      line.firstChild.textContent = text;
      termBody.appendChild(line);
      termBody.scrollTop = termBody.scrollHeight;
    },
    key(ch) {
      if (line) line.lastChild.textContent += ch;
    },
    line(text, cls = "") {
      if (!ensure()) return;
      const el = document.createElement("div");
      el.className = cls;
      el.textContent = text || " ";
      termBody.appendChild(el);
      termBody.scrollTop = termBody.scrollHeight;
    },
  };

  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", ensure);
  else ensure();
})();
