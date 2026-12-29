/* The app's entry: the router in BasisApp, signed in as src/sign-in.ts says. */

import "./styles.css";
import { BasisApp } from "@basis/ui";
import { StrictMode } from "react";
import { createRoot } from "react-dom/client";

import { queryClient } from "./query-client.ts";
import { router } from "./router.ts";
import { signIn } from "./sign-in.ts";

const root = document.querySelector("#root");
if (root === null) {
  throw new Error("index.html has no #root element for the app to render into.");
}
createRoot(root).render(
  <StrictMode>
    <BasisApp queryClient={queryClient} router={router} signIn={signIn} />
  </StrictMode>,
);
