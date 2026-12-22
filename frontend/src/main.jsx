import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import App from "./App.jsx";
import "./styles/base.css";
import "./styles/settings.css";

// Older versions of the page saved an AI countdown here; the server decides now.
try { localStorage.removeItem("repo-analyser:ai-ready-at"); } catch { /* ignore */ }

createRoot(document.getElementById("root")).render(<StrictMode><App /></StrictMode>);
