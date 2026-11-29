import { StrictMode } from "react";
import { renderToString } from "react-dom/server";
import { Landing } from "./landing";

export const render = () => renderToString(<StrictMode><Landing /></StrictMode>);
