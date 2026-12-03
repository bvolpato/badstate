import { StrictMode, useState } from "react";
import { createRoot } from "react-dom/client";
import "computer-modern/cmu-serif.css";
import "computer-modern/cmu-concrete.css";
import "computer-modern/cmu-typewriter-text.css";
import "./style.css";
import { ALL_CLAIMS, Board } from "./board";
import { ClaimPage } from "./claim";
import { HELD, useIndex, useRoute, when } from "./data";
import logo from "../../brand/logo-dark.svg";
import { FleetPage, Graveyard, LabPage, Overview, SystemPage, WinsPage } from "./pages";
import { ScopeCorrection } from "./parts";
import { ReportPage } from "./report";

function App() {
  const [reload, setReload] = useState(0);
  const [filters, setFilters] = useState(ALL_CLAIMS);
  const { data: index, error } = useIndex(reload);
  const route = useRoute();
  const refresh = () => setReload((value) => value + 1);
  if (error) return <main><p role="alert">The ledger could not load. {error}</p><button onClick={refresh}>Retry</button></main>;
  if (!index) return <p className="empty">Loading…</p>;
  const [page, a, b] = route;
  // The results website starts with its list. Your own ledgers start with what can go wrong.
  const own = index.live || Boolean(HELD);
  const system = index.systems.find((item) => item.slug === a);
  const releases = index.wins.filter((win) => win.state === "published" && win.claims.includes(`${a}/${b}`));
  const context = {
    releases, published: releases.some((win) => !!win.page), question: system?.question,
    url: !HELD && /^https?:$/.test(location.protocol) ? location.origin + location.pathname + location.hash : "",
  };
  return (
    <>
      <header>
        <a className="brand" href={own ? "#/" : "../"}><img src={logo} alt="badstate" height={34} /></a>
        <nav>
          <a href="#/">results</a>
          {own && <a href="#/all">claims</a>}
          {!own && <a href="#/board">evidence</a>}
          {index.wins.length > 0 && <a href="#/wins">wins</a>}
          {index.systems.filter((item) => item.labs.length > 0).map((item) => <a key={item.slug} href={`#/lab/${item.slug}/0`}>{item.slug} lab</a>)}
          <a href="#/fleet">fleet</a>
          <a href="#/graveyard">graveyard</a>
        </nav>
        <span className="faint">{index.live ? when(index.generated) : new Date(index.generated * 1000).toISOString().slice(0, 10)}{index.live && <button className="ref" onClick={refresh}>refresh</button>}</span>
      </header>
      <main>
        {(page === "r" || page === "c") && releases.map((win) => <ScopeCorrection key={win.id} win={win} />)}
        {page === "r" ? <ReportPage reference={`${a}/${b}`} context={context} reload={reload} />
          : page === "c" ? <ClaimPage key={`${a}/${b}`} reference={`${a}/${b}`} context={context} notes={index.notes} live={index.live} refresh={refresh} reload={reload} />
          : page === "s" && system ? <SystemPage system={system} />
          : page === "lab" && system ? <LabPage lab={system.labs[Number(b) || 0]} />
          : page === "fleet" ? <FleetPage index={index} />
          : page === "wins" ? <WinsPage index={index} />
          : page === "graveyard" ? <Graveyard index={index} />
          : page === "board" || (own && page !== "all") ? <Board index={index} filters={filters} setFilters={setFilters} />
          : <Overview index={index} />}
      </main>
    </>
  );
}

createRoot(document.getElementById("root")!).render(<StrictMode><App /></StrictMode>);
