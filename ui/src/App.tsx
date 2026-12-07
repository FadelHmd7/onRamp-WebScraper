import { lazy, Suspense } from "react";
import { NavLink, Route, Routes } from "react-router";

import { AuthProvider, RequireAuth } from "./auth";
import { HealthBadge } from "./components/HealthBadge";
import { Robot } from "./components/Robot";
import { Loading } from "./components/Spinner";
import { UserMenu } from "./components/UserMenu";
import { Ask } from "./pages/Ask";
import { Dashboard } from "./pages/Dashboard";
import { DocumentPage } from "./pages/Document";
import { Login } from "./pages/Login";
import { Search } from "./pages/Search";
import { ThemeToggle } from "./theme";
import { ToastProvider } from "./toast";

// The graph page brings Cytoscape.js (about 400 kB): loaded only when opened.
const Graph = lazy(() => import("./pages/Graph").then((m) => ({ default: m.Graph })));

export function App() {
  return (
    <AuthProvider>
      <ToastProvider>
        <Routes>
          <Route path="/login" element={<Login />} />
          <Route
            path="*"
            element={
              <RequireAuth>
                <Shell />
              </RequireAuth>
            }
          />
        </Routes>
      </ToastProvider>
    </AuthProvider>
  );
}

function Shell() {
  return (
    <div className="shell">
      <header className="topbar">
        <span className="brand">
          <span className="brand-mark">
            <Robot mood="idle" size={30} />
          </span>
          <span className="brand-name">
            onRamp <span>Scraper</span>
          </span>
        </span>
        <nav aria-label="Main">
          <NavLink to="/" end>
            Dashboard
          </NavLink>
          <NavLink to="/search">Search</NavLink>
          <NavLink to="/ask">Ask</NavLink>
          <NavLink to="/graph">Graph</NavLink>
        </nav>
        <HealthBadge />
        <ThemeToggle />
        <UserMenu />
      </header>
      <main className="content">
        <Routes>
          <Route path="/" element={<Dashboard />} />
          <Route path="/search" element={<Search />} />
          <Route path="/ask" element={<Ask />} />
          <Route
            path="/graph"
            element={
              <Suspense fallback={<Loading>Loading the graph…</Loading>}>
                <Graph />
              </Suspense>
            }
          />
          <Route path="/documents/:id" element={<DocumentPage />} />
          <Route path="*" element={<NotFound />} />
        </Routes>
      </main>
    </div>
  );
}

function NotFound() {
  return (
    <section>
      <h1>Not found</h1>
      <p className="muted">There is no page at this address.</p>
    </section>
  );
}
