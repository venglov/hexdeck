import { ButtonItem, DropdownItem, ToggleField } from "@decky/ui";

import { pasteAgain, truncate } from "../common";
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
          { data: "paste", label: "Pasting (Hex, any language)" },
          { data: "type", label: "Typing (US keyboard, A–Z only)" },
        ]}
        selectedOption={config.output}
        onChange={(option) => update("output", option.data)}
      />
      <ToggleField
        label="Press Enter after"
        description="Sends a chat message straight away. A line break in what you said never presses Enter."
        checked={config.press_enter}
        onChange={(value) => update("press_enter", value)}
      />
      <ToggleField
        label="Add a space after"
        description="So the next dictation into the same field doesn't run into this one. Not when Enter is pressed."
        checked={config.space_after}
        onChange={(value) => update("space_after", value)}
      />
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
