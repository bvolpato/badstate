import { StrictMode } from "react";
import { hydrateRoot } from "react-dom/client";
import "computer-modern/cmu-serif.css";
import "computer-modern/cmu-concrete.css";
import "computer-modern/cmu-typewriter-text.css";
import "./site.css";
import { Landing } from "./landing";

hydrateRoot(document.getElementById("root")!, <StrictMode><Landing /></StrictMode>);
