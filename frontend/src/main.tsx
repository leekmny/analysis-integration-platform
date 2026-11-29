import { useEffect, useState } from "react";
import { createRoot } from "react-dom/client";
import { Layers2, MenuSquare, Monitor } from "lucide-react";
import { RunList } from "./List";
import { NewRun } from "./NewRun";
import { Detail } from "./Detail";
import "./styles.css";

function App() {
  const [hash, setHash] = useState(location.hash);
  useEffect(() => {
    const change = () => {
      setHash(location.hash);
      window.scrollTo(0, 0);
    };
    window.addEventListener("hashchange", change);
    return () => window.removeEventListener("hashchange", change);
  }, []);
  const [path, params] = (hash.slice(1) || "/").split("?");
  const id = path.match(/^\/runs\/([A-Za-z0-9_.-]+)$/)?.[1];
  const isNew = path === "/new";
  return (
    <>
      <a
        className="skip"
        href="#main"
        onClick={(e) => {
          e.preventDefault();
          document.querySelector("main")?.focus();
        }}
      >
        본문으로 이동
      </a>
      <header className="app-bar">
        <div className="bar-inner">
          <a className="brand" href="#/">
            <span className="mark">
              <Layers2 size={22} />
            </span>
            Analysis Integration
          </a>
          <nav aria-label="작업대">
            <a href="#/" className={!isNew ? "current" : ""}>
              <MenuSquare size={16} />
              실행 목록
            </a>
            <a href="#/new" className={isNew ? "current" : ""}>
              작업 등록
            </a>
          </nav>
          <span className="local">
            <Monitor size={14} />
            로컬 작업대
          </span>
        </div>
      </header>
      <main id="main" tabIndex={-1} className="container">
        {id ? (
          <Detail key={id} id={id} />
        ) : isNew ? (
          <NewRun key={hash} demo={new URLSearchParams(params).has("demo")} />
        ) : (
          <RunList />
        )}
      </main>
      <footer>
        <span>analysis-integration-platform</span>
        <span>
          계약 <code>0.1.0</code>
        </span>
      </footer>
    </>
  );
}
createRoot(document.getElementById("root")!).render(<App />);
