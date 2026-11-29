import { StrictMode, useState } from "react";
import { createRoot } from "react-dom/client";
import "computer-modern/cmu-serif.css";
import "computer-modern/cmu-concrete.css";
import "computer-modern/cmu-typewriter-text.css";
import "./style.css";
import { ClaimPage } from "./claim";
import { useIndex, useRoute, when } from "./data";
import logo from "../../brand/logo-dark.svg";
import { FleetPage, Graveyard, LabPage, Overview, SystemPage, WinsPage } from "./pages";

function App() {
  const [reload, setReload] = useState(0);
  const { data: index, error } = useIndex(reload);
  const route = useRoute();
  const refresh = () => setReload((value) => value + 1);
  if (error) return <p className="empty">The data did not load. {error}</p>;
  if (!index) return <p className="empty">Loading…</p>;
  const [page, a, b] = route;
  const system = index.systems.find((item) => item.slug === a);
  return (
    <>
      <header>
        <a className="brand" href={index.live ? "#/" : "../"}><img src={logo} alt="badstate" height={34} /></a>
        <nav>
          <a href="#/">{index.live ? "systems" : "results"}</a>
          <a href="#/wins">wins</a>
          {index.systems.filter((item) => item.labs.length > 0).map((item) => <a key={item.slug} href={`#/lab/${item.slug}/0`}>{item.slug} lab</a>)}
          <a href="#/fleet">fleet</a>
          <a href="#/graveyard">graveyard</a>
        </nav>
        <span className="faint">{index.live ? when(index.generated) : new Date(index.generated * 1000).toISOString().slice(0, 10)}{index.live && <button className="ref" onClick={refresh}>refresh</button>}</span>
      </header>
      <main>
        {page === "c" ? <ClaimPage reference={`${a}/${b}`} notes={index.notes} live={index.live} refresh={refresh} reload={reload} />
          : page === "s" && system ? <SystemPage system={system} />
          : page === "lab" && system ? <LabPage lab={system.labs[Number(b) || 0]} />
          : page === "fleet" ? <FleetPage index={index} />
          : page === "wins" ? <WinsPage index={index} />
          : page === "graveyard" ? <Graveyard index={index} />
          : <Overview index={index} />}
      </main>
    </>
  );
}

createRoot(document.getElementById("root")!).render(<StrictMode><App /></StrictMode>);
