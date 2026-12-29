// In-memory component fixture. No connection or command transport.
import { createRoot } from "react-dom/client";
import { MuseV9Shell } from "../../../../src/stage-e-genui/v9/MuseV9Shell";
import { projectWorkbenchFacts, type WorkbenchInput } from "../../../../src/stage-e-genui/workbenchFacts";
import "../../../../src/stage-e-genui/genui.css";

const { workspaces, view } = (window as Window & { sample: WorkbenchInput }).sample;
const facts = projectWorkbenchFacts({
  workspaces, view, goalId: view!.id, connection: "connected", readAt: null,
  sse: { state: "closed", updates: 0 },
});
createRoot(document.getElementById("root")!).render(
  <MuseV9Shell approved={view!.text} facts={facts} view={view} />
);
