import React from "react";
import ReactDOM from "react-dom/client";
import { BrowserRouter } from "react-router-dom";
import "@xyflow/react/dist/style.css";
import "./styles.css";
import "./overview.css";
import "./networth.css";
import { startTheme } from "./theme";
import { initAuth } from "./auth";
import App from "./App";

startTheme();
const root = ReactDOM.createRoot(document.getElementById("root")!);

initAuth()
  .then(() =>
    root.render(
      <React.StrictMode>
        <BrowserRouter>
          <App />
        </BrowserRouter>
      </React.StrictMode>,
    ),
  )
  .catch((e) => root.render(<div className="fatal">Could not start the hub: {String(e)}</div>));
