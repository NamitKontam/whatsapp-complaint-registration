import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import "./index.css";
import RootApplication from "./AppRouter";

createRoot(document.getElementById("root")).render(
  <StrictMode>
    <RootApplication />
  </StrictMode>
);
