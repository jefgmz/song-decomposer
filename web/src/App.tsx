import { useEffect, useRef } from "react";
import { useLang, t } from "./i18n";
import { HashRouter, Route, Routes, useLocation, useNavigationType } from "react-router-dom";
import { AppHeader } from "./components/AppHeader";
import { HealthContext } from "./hooks/healthContext";
import { useHealth } from "./hooks/useHealth";
import { AccessPage } from "./pages/AccessPage";
import { ComparePage } from "./pages/ComparePage";
import { LibraryPage } from "./pages/LibraryPage";
import { NotFoundPage } from "./pages/NotFoundPage";
import { QaPage } from "./pages/QaPage";
import { TrackPage } from "./pages/TrackPage";

// Hash routing (/#/tema/<id>): works when the backend serves web/dist at "/" with no SPA fallback.
export function App() {
  const { state: health, recheck } = useHealth();
  // Subscribing here re-renders the whole tree when the language changes.
  useLang();
  if (health.kind === "locked") return <AccessPage onEnter={recheck} />;
  return (
    <HealthContext.Provider value={health}>
      <HashRouter>
        <ScrollToTop />
        {/* A button: with hash routing, href="#main" would be a route. */}
        <button type="button" className="skip-link" onClick={() => document.getElementById("main")?.focus()}>
          {t("app.skip")}
        </button>
        <AppHeader />
        <main id="main" tabIndex={-1}>
          <Routes>
            <Route path="/" element={<LibraryPage />} />
            <Route path="/tema/:id/:tab?" element={<TrackPage />} />
            <Route path="/comparar" element={<ComparePage />} />
            <Route path="/qa" element={<QaPage />} />
            <Route path="*" element={<NotFoundPage />} />
          </Routes>
        </main>
      </HashRouter>
    </HealthContext.Provider>
  );
}

/** New pages start at the top; back and forward keep the browser's own scroll position. */
function ScrollToTop() {
  // The tabs of a track (/tema/<id>/<tab>) are the same page.
  const pathname = useLocation().pathname.split("/").slice(0, 3).join("/");
  const type = useNavigationType();
  const last = useRef(pathname);
  useEffect(() => {
    if (last.current === pathname) return;
    last.current = pathname;
    if (type !== "POP") window.scrollTo(0, 0);
  }, [pathname, type]);
  return null;
}
