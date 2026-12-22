import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { App } from "./App";
import "./styles/base.css";
import "./styles/app.css";
import "./styles/library.css";
import "./styles/track.css";
import "./styles/charts.css";
import "./styles/qa.css";
import "./styles/compare.css";
import "./styles/roll.css";

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <App />
  </StrictMode>,
);
