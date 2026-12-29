import type { WorkbenchFacts, WorkbenchView } from "../workbenchFacts";
import type { V9IntentResult } from "./types";

export interface MuseV9ShellProps {
  personalSpace?: boolean;
  projectShelf?: import("../projectShelf").ProjectShelf;
  personalIntake?: import("../personalIntake").PersonalIntake;
  discussions?: import("./discussions").DiscussionClient;
  members?: import("./membersClient").MembersClient;
  approved?: string;
  duplicateObjective?: string;
  handoverObjective?: string;
  reviewObjective?: string;
  reviewQuestions?: boolean;
  trialNoSigner?: boolean;
  costScope?: import("../costs").CostScope;
  remainingObjectives?: string[];
  inventorySize?: number;
  development?: import("../development").DevelopmentScope;
  facts?: WorkbenchFacts | null;
  view?: WorkbenchView | null;
  onIntent?: (actionId: string, text?: string) => void | Promise<V9IntentResult>;
  discussionView?:string;
  recheckPersonal?:()=>void;
  onConnect?: (key: string) => Promise<void>;
  onDisconnect?: () => Promise<void>;
  onExitV9?: () => void;
}
