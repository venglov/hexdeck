import { ButtonItem, DialogButton, DropdownItem, Field, Focusable, TextField, ToggleField } from "@decky/ui";
import { useEffect, useState } from "react";

import { setConfig } from "../api";
import { ENDING_NOTES, endingOptions, pasteAgain, truncate } from "../common";
import { Loaded, typingWarning } from "../state";
import { Vocabulary } from "./vocabulary";

/** How Hex writes Chinese (`chinese_script`), by its setting values. */
const SCRIPT_LABELS: Record<string, string> = {
  simplified: "Simplified",
  traditional_tw: "Traditional (Taiwan)",
  traditional_hk: "Traditional (Hong Kong)",
};

/** Hex's own text settings, shown when the running Hex lists them. */
function HexText({ data }: { data: Loaded }) {
  const { hexSettings, hexChoices, updateHex, speak, saved } = data;
  const onOff = (value: boolean) => (value ? "on" : "off");
  const chinese = ["zh", "yue"].includes(speak) || ["zh", "yue"].includes(saved);
  const script = typeof hexSettings.chinese_script === "string" ? hexSettings.chinese_script : undefined;

  return (
    <>
      {typeof hexSettings.clean_up_what_i_say === "boolean" && (
        <ToggleField
          label="Clean up what I say"
          description="English only: takes out ums, repeats and corrections, and writes numbers, emails and links as text"
          checked={hexSettings.clean_up_what_i_say}
          onChange={(value) => updateHex("clean_up_what_i_say", onOff(value))}
        />
      )}
      {chinese && hexChoices.chinese_script && (
        <DropdownItem
          label="Chinese characters"
          rgOptions={hexChoices.chinese_script.map(({ value, label }) => ({ data: value, label: SCRIPT_LABELS[value] ?? label }))}
          selectedOption={script}
          strDefaultLabel={script ? SCRIPT_LABELS[script] ?? script : "Simplified"}
          onChange={(option) => updateHex("chinese_script", option.data)}
        />
      )}
      {chinese && typeof hexSettings.cjk_spacing === "boolean" && (
        <ToggleField
          label="Space around English words"
          description="Puts a space between Chinese characters and English words or numbers"
          checked={hexSettings.cjk_spacing}
          onChange={(value) => updateHex("cjk_spacing", onOff(value))}
        />
      )}
    </>
  );
}

/** The "custom" ending's text, saved with Save or Enter. */
function EndingText({ data }: { data: Loaded }) {
  const { state, refresh } = data;
  const saved = state.config.ending_text;
  const [draft, setDraft] = useState(saved);
  const [problem, setProblem] = useState("");
  useEffect(() => setDraft(saved), [saved]);

  const save = async () => {
    const answer = await setConfig("ending_text", draft);
    setProblem(answer.ok ? "" : answer.error ?? "Couldn't save the ending");
    refresh();
  };

  return (
    <Field
      label="Custom ending"
      description={problem || "Typed after each dictation, like “, ” or “ - ”. A–Z, digits and punctuation only."}
      childrenLayout="below"
      childrenContainerWidth="max"
    >
      <Focusable flow-children="horizontal" style={{ display: "flex", gap: "10px", alignItems: "center" }}>
        <div style={{ flex: 1, minWidth: 0 }}>
          <TextField
            value={draft}
            placeholder=", "
            onChange={(event) => { setDraft(event.target.value); setProblem(""); }}
            onKeyDown={(event) => { if (event.key === "Enter") save(); }}
          />
        </div>
        <DialogButton
          style={{ width: "auto", minWidth: "90px", flex: "none" }}
          disabled={draft === saved}
          onClick={save}
        >
          Save
        </DialogButton>
      </Focusable>
    </Field>
  );
}

/** Where the text goes once it's heard. */
export function TextTab({ data }: { data: Loaded }) {
  const { state, speak, update } = data;
  const { config } = state;

  return (
    <>
      <DropdownItem
        label="Insert text by"
        description={config.output === "paste"
          ? "Hex pastes the text, in any language"
          : [
            "Types on a virtual US keyboard, for games that ignore paste. Only A–Z, digits and punctuation:"
              + " accents are dropped (é → e), other scripts like Cyrillic or Chinese are skipped.",
            typingWarning(speak),
          ].filter(Boolean).join(" ")}
        rgOptions={[
          { data: "paste", label: "Pasting (any language)" },
          { data: "type", label: "Typing (A–Z only)" },
        ]}
        selectedOption={config.output}
        onChange={(option) => update("output", option.data)}
      />
      <DropdownItem
        label="End with"
        description={config.ending === "enter"
          ? `${ENDING_NOTES.enter}. A line break in what you said never presses Enter.`
          : ENDING_NOTES[config.ending]}
        rgOptions={endingOptions(config)}
        selectedOption={config.ending}
        onChange={(option) => update("ending", option.data)}
      />
      {config.ending === "custom" && <EndingText data={data} />}
      {state.hex.running && <HexText data={data} />}
      {state.hex.running && (
        <ButtonItem
          label="Last dictation"
          description={state.last_text ? `“${truncate(state.last_text, 200)}”` : "Inserts the last text again if it missed the field"}
          disabled={config.output === "type" && !state.last_text}
          onClick={pasteAgain}
        >
          {config.output === "type" ? "Type again" : "Paste again"}
        </ButtonItem>
      )}
      {state.hex.running && <Vocabulary data={data} />}
    </>
  );
}
