// ai-assistant (Bugalug toolkit), web side.
//   import { AssistantPanel } from "@toolkits/ai-assistant";
//   <AssistantPanel contextId={film} context={() => words} actions={[...]} />
export { type Action } from "./actions";
export { AssistantPanel, type AssistantPanelProps } from "./AssistantPanel";
export { type ContextBarData } from "./ContextBar";
export { assistantClient, follow, problem, type AssistantEvent, type ConversationView, type Model, type Overview, type QueueItem, type Team } from "./client";
export { screenSummary } from "./screen";
export { WorkList } from "./WorkList";
export { mountAsk, type AskAnswer, type AskHandle, type AskLink, type AskOptions } from "./ask";
