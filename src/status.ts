import { HexModel, State, installProgress, modelProgress } from "./api";
import { preparationOf } from "./state";

export type Tone = "ok" | "recording" | "busy" | "off" | "warn" | "setup";

/** What the fix is, when there is one thing to do next. */
export type StatusAction = "install" | "models" | "takeover" | "restart" | "update";

export type Status = {
  tone: Tone;
  title: string;
  /** One line under the title; `instruction` replaces it with "Hold L4 + R4 and speak". */
  detail?: string;
  instruction?: "ready" | "recording";
  /** A bar: a percentage, or null when the total isn't known. */
  progress?: number | null;
  action?: StatusAction;
  /** The setup step to do next (1: install Hex, 2: pick a model) while setting up. */
  step?: 1 | 2;
};

const needsModel = (state: State) => {
  const listener = state.hex.listener.toLowerCase();
  return listener.includes("model") || listener.includes("setup") || state.hex.model.installed === false;
};

/**
 * The one thing to tell the player right now, most urgent first. Hex's own
 * listener status ("Listening") never shows as is: it reads as "recording".
 */
export function describe(state: State, models: HexModel[]): Status {
  const { hex, session, install, phase, config } = state;
  if (install.state === "running") {
    // Over a Hex that's there it is an update, not the first setup step.
    return { tone: "busy", title: install.stage || "Installing Hex", step: hex.installed ? undefined : 1, ...installProgress(install) };
  }
  if (!hex.installed) {
    return {
      tone: "setup", title: "Set up dictation", step: 1, action: "install",
      detail: install.state === "failed" ? `Install failed: ${install.error}` : undefined,
    };
  }
  if (phase === "recording" || hex.capture === "recording") {
    return { tone: "recording", title: "Recording…", instruction: "recording" };
  }
  if (phase === "transcribing" || hex.capture === "transcribing") return { tone: "busy", title: "Transcribing…" };
  if (session.kind === "desktop" && !hex.running) {
    return { tone: "off", title: "Hex isn't running", detail: "In Desktop Mode HexDeck uses the Hex you start yourself." };
  }
  if (session.kind !== "desktop") {
    if (!config.enabled) return { tone: "off", title: "Off", detail: "Hex is stopped and its memory is free." };
    if (!hex.running) {
      return hex.service_error
        ? { tone: "warn", title: "Hex isn't running", detail: hex.service_error, action: "restart" }
        : { tone: "busy", title: "Starting Hex…" };
    }
  }
  const preparation = preparationOf(state, models);
  if (preparation?.loading) {
    return {
      tone: "busy", title: preparation.title, progress: null,
      detail: "Already downloaded. A big model takes up to 30 s to load.",
    };
  }
  if (preparation) {
    return {
      tone: "busy", title: preparation.title,
      ...modelProgress(preparation.model, hex.model.downloaded_bytes),
    };
  }
  if (hex.model.error) return { tone: "warn", title: "Model problem", detail: hex.model.error, action: "models" };
  if (needsModel(state)) return { tone: "setup", title: "Set up dictation", step: 2, action: "models" };
  if (session.kind === "gamescope" && hex.external) {
    return {
      tone: "ok", title: "Ready", instruction: "ready", action: "takeover",
      detail: "Using a Hex that was already running. If text doesn't reach your game, run Hex for Game Mode.",
    };
  }
  if (hex.updatable) {
    return { tone: "ok", title: "Ready", instruction: "ready", action: "update", detail: "A newer Hex is out." };
  }
  return {
    tone: "ok", title: "Ready", instruction: "ready",
    detail: session.kind === "desktop" ? "Desktop Mode · using your Hex" : undefined,
  };
}
