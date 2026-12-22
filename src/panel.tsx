import { ButtonItem, DialogButton, DropdownItem, Field, Focusable, PanelSection, PanelSectionRow, ToggleField } from "@decky/ui";
import { useState } from "react";

import {
  Config,
  HexModel,
  bytesLabel,
  installHex,
  languageCount,
  languageName,
  restartHex,
  takeOverHex,
  testDictation,
  updateHex,
} from "./api";
import { Bar, COLORS, ENDING_NOTES, Keys, STYLES, endingOptions, openPage, pasteAgain, report, truncate } from "./common";
import { Loaded, typingWarning, useHexDeck } from "./state";
import { Status, StatusAction, Tone, describe } from "./status";

const TONE_COLORS: Record<Tone, string> = {
  ok: COLORS.ok, recording: COLORS.recording, busy: COLORS.accent, off: COLORS.muted, warn: COLORS.warn, setup: COLORS.accent,
};

const BROWSE = "__browse__";

const ACTIONS: Record<StatusAction, { label: string; run: () => void | Promise<void> }> = {
  install: { label: "Install Hex", run: () => report(installHex) },
  models: { label: "Choose a model", run: () => openPage("models") },
  takeover: { label: "Run Hex for Game Mode", run: () => report(takeOverHex) },
  restart: { label: "Restart Hex", run: () => report(restartHex, "Hex restarted") },
  update: { label: "Update Hex", run: () => report(updateHex) },
};

const SETUP_STEPS = ["Install Hex", "Pick a model for your language", "Try it"];

/** What to press, as the status calls for it. */
function Instruction({ kind, config }: { kind: Status["instruction"]; config: Config }) {
  const binding = <Keys buttons={config.binding} />;
  const hold = config.trigger_mode === "hold";
  switch (kind) {
    case "recording": return hold ? <>Let go of {binding} to finish</> : <>Press {binding} again to finish</>;
    case "ready": return hold ? <>Hold {binding} and speak</> : <>Press {binding}, speak, press again</>;
    default: return null;
  }
}

/** "25 languages" / "English only", in a sentence. */
const languageSummary = (model: HexModel) =>
  model.supported_languages.length === 1 ? `${languageCount(model)} only` : languageCount(model);

/**
 * The card at the top of the panel: what dictation is doing, what to press,
 * what it heard last, and, when something is in the way, the one button
 * that fixes it.
 */
function StatusCard({ data, status }: { data: Loaded; status: Status }) {
  const { state, refresh } = data;
  const action = status.action && ACTIONS[status.action];
  const act = async () => {
    await action?.run();
    refresh();
  };

  return (
    <>
      <PanelSectionRow>
        <div className="hexdeck-card" style={{ padding: "10px 12px", margin: "2px 0 6px" }}>
          <div style={{ display: "flex", alignItems: "center", gap: "8px", fontWeight: 600, fontSize: "15px" }}>
            <span style={{
              width: "9px", height: "9px", borderRadius: "50%", flex: "none", background: TONE_COLORS[status.tone],
              animation: status.tone === "recording" ? "hexdeck-pulse 1s ease-in-out infinite" : undefined,
            }} />
            {status.title}
          </div>
          {status.step && (
            <div style={{ marginTop: "6px", fontSize: "12px" }}>
              {SETUP_STEPS.map((step, index) => (
                <div key={step} style={{ color: index + 1 === status.step ? undefined : COLORS.muted }}>
                  {index + 1 < status.step! ? "✓" : `${index + 1}.`} {step}
                </div>
              ))}
            </div>
          )}
          {status.instruction && (
            <div style={{ marginTop: "6px", fontSize: "13px" }}>
              <Instruction kind={status.instruction} config={state.config} />
            </div>
          )}
          {status.progress !== undefined && <Bar progress={status.progress} />}
          {status.detail && <div style={{ marginTop: "4px", fontSize: "12px", color: COLORS.muted }}>{status.detail}</div>}
          {status.tone === "ok" && state.last_error && (
            <div style={{ marginTop: "6px", fontSize: "12px", color: COLORS.warn }}>{state.last_error}</div>
          )}
          {status.tone === "ok" && !state.last_error && state.last_text && (
            <div style={{ marginTop: "6px", fontSize: "12px", color: COLORS.muted, fontStyle: "italic" }}>
              “{truncate(state.last_text, 110)}”
            </div>
          )}
        </div>
      </PanelSectionRow>
      {action && (
        <PanelSectionRow>
          <ButtonItem layout="below" onClick={act}>{action.label}</ButtonItem>
        </PanelSectionRow>
      )}
    </>
  );
}

/** What the model in use does about language: a setting, or a line saying it needs none. */
function LanguageRow({ data, model }: { data: Loaded; model: HexModel }) {
  if (model.language_mode !== "choice") {
    return (
      <PanelSectionRow>
        <Field label="Language" description={model.language_mode === "automatic"
          ? `${model.name} hears which of its ${languageSummary(model)} you speak`
          : `${model.name} knows ${languageSummary(model)}`} />
      </PanelSectionRow>
    );
  }
  const current = model.language_choices.includes(data.saved) ? data.saved : undefined;
  return (
    <PanelSectionRow>
      <DropdownItem
        label="Language"
        menuLabel="Dictation language"
        rgOptions={model.language_choices.map((code) => ({
          data: code,
          label: code === "auto" ? "Automatic (detect)" : languageName(code),
        }))}
        selectedOption={current}
        strDefaultLabel={data.saved ? languageName(data.saved) : "—"}
        onChange={(option) => data.setSpeak(option.data)}
      />
    </PanelSectionRow>
  );
}

/**
 * The Quick Access panel: the state at a glance and the few things that
 * change mid-game. Everything else is on the full-screen page.
 */
export function Panel() {
  const loading = useHexDeck();
  const [testing, setTesting] = useState(false);
  const [heard, setHeard] = useState<string | null>(null);

  if (!loading.state) {
    return (
      <PanelSection>
        <PanelSectionRow><Field label="Loading…" /></PanelSectionRow>
      </PanelSection>
    );
  }
  const data = loading as Loaded;
  const { state, models, selected, preparing, preparation, speak, update, choose } = data;
  const { config, hex, session } = state;
  const status = describe(state, models);
  const downloaded = models.filter((model) => model.installed || model.selected);
  // Hex runs and has a model: it can be used.
  const usable = hex.running && status.step !== 2;
  const memory = hex.running && hex.owned && hex.memory ? ` and frees ${bytesLabel(hex.memory)}` : "";

  const runTest = async () => {
    setTesting(true);
    setHeard(null);
    const answer = await testDictation(4);
    setTesting(false);
    setHeard(answer.ok ? (answer.text ? `“${answer.text}”` : "No speech heard") : answer.error ?? "Test failed");
  };

  return (
    <>
      <style>{STYLES}</style>
      <PanelSection>
        <StatusCard data={data} status={status} />
        {hex.installed && (
          <PanelSectionRow>
            <ToggleField
              label="Dictation"
              description={session.kind === "desktop"
                ? "Whether the controller binding dictates"
                : config.enabled ? `Off stops Hex${memory}` : "On starts Hex for Game Mode"}
              checked={config.enabled}
              onChange={(value) => update("enabled", value)}
            />
          </PanelSectionRow>
        )}
      </PanelSection>

      {usable && (
        <PanelSection title="Speech">
          <PanelSectionRow>
            <DropdownItem
              label="Model"
              menuLabel="Downloaded models"
              disabled={!!preparing}
              description={preparation
                ? preparation.title
                : selected ? [selected.wait, languageSummary(selected)].filter(Boolean).join(" · ") : "None chosen yet"}
              rgOptions={[
                ...downloaded.map((model) => ({ data: model.id, label: model.name })),
                { data: BROWSE, label: "Browse all models…" },
              ]}
              selectedOption={selected?.id}
              strDefaultLabel="Choose…"
              onChange={(option) => {
                if (option.data === BROWSE) return openPage("models");
                const model = models.find((candidate) => candidate.id === option.data);
                if (model && !model.selected) choose(model);
              }}
            />
          </PanelSectionRow>
          {selected && <LanguageRow data={data} model={selected} />}
        </PanelSection>
      )}

      {hex.installed && (
        <PanelSection title="Text">
          <PanelSectionRow>
            <DropdownItem
              label="Insert text by"
              description={config.output === "paste"
                ? "Any language"
                : typingWarning(speak) || "No accents or non-Latin scripts"}
              rgOptions={[
                { data: "paste", label: "Pasting" },
                { data: "type", label: "Typing (A–Z only)" },
              ]}
              selectedOption={config.output}
              onChange={(option) => update("output", option.data)}
            />
          </PanelSectionRow>
          <PanelSectionRow>
            <DropdownItem
              label="End with"
              description={ENDING_NOTES[config.ending]}
              rgOptions={endingOptions(config).filter((option) =>
                option.data !== "custom" || config.ending_text || config.ending === "custom")}
              selectedOption={config.ending}
              onChange={(option) => update("ending", option.data)}
            />
          </PanelSectionRow>
          {usable && (
            <PanelSectionRow>
              <Focusable flow-children="horizontal" style={{ display: "flex", gap: "8px", padding: "8px 0" }}>
                <DialogButton style={{ minWidth: 0, flex: 1, padding: "8px 4px" }} disabled={testing} onClick={runTest}>
                  {testing ? "Speak now…" : "Try it"}
                </DialogButton>
                <DialogButton style={{ minWidth: 0, flex: 1, padding: "8px 4px" }} disabled={config.output === "type" && !state.last_text} onClick={pasteAgain}>
                  Paste again
                </DialogButton>
              </Focusable>
            </PanelSectionRow>
          )}
          {heard !== null && (
            <PanelSectionRow><Field label="Heard in 4 seconds" description={heard} /></PanelSectionRow>
          )}
        </PanelSection>
      )}

      <PanelSection>
        <PanelSectionRow>
          <ButtonItem layout="below" onClick={() => openPage()}>
            All settings
          </ButtonItem>
        </PanelSectionRow>
      </PanelSection>
    </>
  );
}
