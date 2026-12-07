import { DialogButton, Focusable, Navigation, ProgressBar, TextField } from "@decky/ui";
import { toaster } from "@decky/api";
import { Fragment } from "react";

import { Answer, Config, Ending, pasteLast } from "./api";

export const toast = (body: string, title = "HexDeck") => toaster.toast({ title, body, duration: 3500 });

export const truncate = (text: string, length = 140) => (text.length > length ? `${text.slice(0, length - 1)}…` : text);

/** Run an RPC and say how it went: the error, or `done` when there is something to say. */
export const report = async (call: () => Promise<Answer>, done = "", failed = "That didn't work") => {
  const answer = await call();
  const body = answer.ok ? done : answer.error || failed;
  if (body) toast(body);
};

/** The "End with" choices; Custom shows its text once there is one. */
export const endingOptions = (config: Config) => [
  { data: "none" as Ending, label: "Nothing" },
  { data: "space" as Ending, label: "A space" },
  { data: "enter" as Ending, label: "Enter" },
  { data: "custom" as Ending, label: config.ending_text ? `Custom: “${config.ending_text}”` : "Custom text" },
];

export const ENDING_NOTES: Record<Ending, string> = {
  none: "The text only",
  space: "So the next dictation doesn't run into this one",
  enter: "Sends a chat message straight away",
  custom: "Your own text after each dictation",
};

/** Insert the last dictation again. */
export const pasteAgain = () => report(pasteLast, "", "Couldn't insert the text again");

/** The full-screen settings page, and the tab it opens on. */
export const PAGE_ROUTE = "/hexdeck";
export type PageTab = "models" | "controls" | "text" | "audio" | "help";
let requestedTab: PageTab = "models";
export const getRequestedTab = () => requestedTab;
export const openPage = (tab: PageTab = "models") => {
  requestedTab = tab;
  Navigation.Navigate(PAGE_ROUTE);
  Navigation.CloseSideMenus();
};

/** Steam's blue, and the greys its secondary text uses. */
export const COLORS = { accent: "#1a9fff", muted: "#8b929a", ok: "#59bf40", recording: "#ff5c5c", warn: "#ffc82c" } as const;

/** Classes shared by the panel and the page; Steam adds `gpfocus` to the focused element. */
export const STYLES = `
.hexdeck-key { display: inline-block; padding: 0 6px; margin: 0 1px; border: 1px solid rgba(255,255,255,.35); border-radius: 4px; font-size: 0.85em; font-weight: 600; line-height: 1.5; white-space: nowrap; }
.hexdeck-item { border-radius: 4px; outline: none; cursor: pointer; }
.hexdeck-item.gpfocus, .hexdeck-item:hover, .hexdeck-item:focus { background: rgba(255,255,255,.14); box-shadow: 0 0 0 2px rgba(255,255,255,.85); }
.hexdeck-card { background: rgba(255,255,255,.05); border-radius: 4px; }
.hexdeck-chip { display: inline-block; padding: 1px 8px; border-radius: 3px; font-size: 12px; background: rgba(26,159,255,.18); color: #66c0ff; white-space: nowrap; }
@keyframes hexdeck-pulse { 50% { opacity: .35; } }
`;

/** Controller buttons as keycaps: [L4] + [R4]. */
export function Keys({ buttons }: { buttons: string[] }) {
  if (!buttons.length) return <span>no binding</span>;
  return (
    <span style={{ whiteSpace: "nowrap" }}>
      {buttons.map((button, index) => (
        <Fragment key={button}>
          {index > 0 && " + "}
          <span className="hexdeck-key">{button}</span>
        </Fragment>
      ))}
    </span>
  );
}

/**
 * A progress bar the width of its container. Steam's ProgressBarWithInfo puts
 * its bar and status line beside the label, and in the Quick Access panel's
 * narrow width that row runs past the right edge, so this is the bare bar.
 */
export function Bar({ progress }: { progress: number | null }) {
  return (
    <div style={{ width: "100%", padding: "6px 0 2px", boxSizing: "border-box" }}>
      <ProgressBar nProgress={progress ?? undefined} indeterminate={progress === null} />
    </div>
  );
}

/** A text field with a button beside it; Enter in the field presses the button too. */
export function InputRow({ value, placeholder, button, disabled, onChange, onSubmit }: {
  value: string;
  placeholder: string;
  button: string;
  disabled?: boolean;
  onChange: (value: string) => void;
  onSubmit: () => void;
}) {
  return (
    <Focusable flow-children="horizontal" style={{ display: "flex", gap: "10px", alignItems: "center" }}>
      <div style={{ flex: 1, minWidth: 0 }}>
        <TextField
          value={value}
          placeholder={placeholder}
          onChange={(event) => onChange(event.target.value)}
          onKeyDown={(event) => { if (event.key === "Enter") onSubmit(); }}
        />
      </div>
      <DialogButton style={{ width: "auto", minWidth: "90px", flex: "none" }} disabled={disabled} onClick={onSubmit}>
        {button}
      </DialogButton>
    </Focusable>
  );
}
