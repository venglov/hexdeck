import { ConfirmModal, DialogButton, DropdownItem, Field, Focusable, ModalRoot, showModal } from "@decky/ui";
import { useState } from "react";
import { BsCheckLg, BsDownload, BsInfoCircle } from "react-icons/bs";

import {
  HexModel,
  ROLE_LABELS,
  Role,
  bytesLabel,
  cancelModelDownload,
  languageCount,
  languageName,
  modelProgress,
  parseSize,
  removeModel,
} from "../api";
import { Bar, COLORS, report, toast } from "../common";
import { Loaded, isPreparing, languageFor, understands } from "../state";

const isFound = (model: HexModel) => (model.source ?? "").startsWith("found");

/** How the model treats the languages it knows. */
function languageNote(model: HexModel): string {
  switch (model.language_mode) {
    case "automatic": return "Hears which of these you speak, with no language setting";
    case "choice": return model.detects_language
      ? "Detects which of these you speak, or takes the one you pick"
      : "Takes the one of these you pick";
    default: return "";
  }
}

/**
 * In use / Use / Download / progress: the state at a model's right edge.
 * `received`: bytes so far while it downloads; `loading`: Hex is loading it
 * (already downloaded) into memory.
 */
function StateLabel({ model, received, loading }: { model: HexModel; received?: number; loading?: boolean }) {
  if (loading) {
    return (
      <div>
        <div style={{ fontSize: "12px", color: COLORS.accent }}>Loading, up to 30 s</div>
        <Bar progress={null} />
      </div>
    );
  }
  if (received !== undefined) {
    const { progress, detail } = modelProgress(model, received);
    return (
      <div>
        <div style={{ fontSize: "12px", color: COLORS.accent }}>{detail}</div>
        <Bar progress={progress} />
      </div>
    );
  }
  if (model.selected) return <span style={{ color: COLORS.ok, fontWeight: 600 }}><BsCheckLg /> In use</span>;
  if (model.installed) return <span style={{ fontWeight: 600 }}>Use</span>;
  return <span style={{ color: COLORS.accent, fontWeight: 600 }}><BsDownload /> {model.size}</span>;
}

/** Mouse and touch's way to the details; a controller uses Y. */
function InfoButton({ model, onClick }: { model: HexModel; onClick: () => void }) {
  return (
    <span
      role="button" aria-label={`Details of ${model.name}`}
      style={{ padding: "4px", color: COLORS.muted, display: "inline-flex" }}
      onClick={(event) => { event.stopPropagation(); onClick(); }}
    >
      <BsInfoCircle />
    </span>
  );
}

function Heading({ text }: { text: string }) {
  return (
    <div style={{ color: COLORS.muted, fontSize: "12px", textTransform: "uppercase", letterSpacing: ".05em", margin: "18px 0 6px" }}>{text}</div>
  );
}

/** What A does on a model. */
type Action = { label: string; run: () => void };

/** Everything about one model, with the actions the list has on buttons. */
function ModelDetails({ model, speak, primary, onDelete, closeModal }: {
  model: HexModel; speak: string;
  primary?: Action;
  onDelete?: () => void;
  closeModal?: () => void;
}) {
  const languages = model.supported_languages;
  const note = languageNote(model);
  const then = (run: () => void) => () => { closeModal?.(); run(); };
  return (
    <ModalRoot closeModal={closeModal} onCancel={closeModal}>
      <div style={{ fontSize: "20px", fontWeight: 600, marginBottom: "6px" }}>{model.name}</div>
      {model.description && <div style={{ marginBottom: "6px" }}>{model.description}</div>}
      <div style={{ color: COLORS.muted, fontSize: "13px", marginBottom: "14px" }}>
        {[model.wait && `${model.wait} on the Deck after 30 s of talking`, model.size,
          model.selected ? "in use" : model.installed ? "downloaded" : "not downloaded"].filter(Boolean).join(" · ")}
      </div>
      <div style={{ fontWeight: 600, marginBottom: "4px" }}>Languages ({languages.length})</div>
      {note && <div style={{ color: COLORS.muted, fontSize: "13px", marginBottom: "6px" }}>{note}.</div>}
      <div style={{ fontSize: "13px", lineHeight: 1.6, marginBottom: "14px" }}>
        {languages.length === 0 && "Hex doesn't say"}
        {languages.map((code, index) => (
          <span key={code} style={code === speak ? { color: COLORS.accent, fontWeight: 600 } : undefined}>
            {languageName(code)}{index < languages.length - 1 ? ", " : ""}
          </span>
        ))}
      </div>
      {model.vocabulary && (
        <div style={{ color: COLORS.muted, fontSize: "13px", marginBottom: "14px" }}>
          {model.vocabulary === "none" ? "Doesn't read your vocabulary." : "Reads your vocabulary (Text tab)."}
        </div>
      )}
      {isFound(model) && (
        <div style={{ color: COLORS.muted, fontSize: "13px", marginBottom: "14px" }}>
          Another app downloaded this file, so HexDeck leaves it alone.
        </div>
      )}
      <Focusable flow-children="horizontal" style={{ display: "flex", gap: "10px" }}>
        {primary && <DialogButton onClick={then(primary.run)}>{primary.label}</DialogButton>}
        {onDelete && <DialogButton onClick={then(onDelete)}>Delete ({model.size})</DialogButton>}
        <DialogButton onClick={closeModal}>Close</DialogButton>
      </Focusable>
    </ModalRoot>
  );
}

/**
 * The model picker. It starts from the language you speak (any, until you
 * say): the picks for it as cards, then the other models that understand it,
 * then what you have downloaded for other languages; the rest stay folded
 * away. One row is one model: A uses or downloads it, X deletes it, Y opens its details.
 */
export function ModelsTab({ data }: { data: Loaded }) {
  const { state, models, guide, diskFree, speak, preparing, preparation, choose, setSpeak, reloadModels } = data;
  const [showOthers, setShowOthers] = useState(false);

  if (!state.hex.running) {
    return <Field label="Models" description={state.hex.installed
      ? "Available once Hex is running. Turn Dictation on in the HexDeck panel."
      : "Install Hex from the HexDeck panel first."} />;
  }

  const picks = (guide[speak] ?? []).flatMap(([id, role]) => {
    const model = models.find((candidate) => candidate.id === id);
    return model ? [{ model, role }] : [];
  });
  /** Hex is downloading this model, or loading it (`loading`). */
  const downloading = (model: HexModel) => isPreparing(model, preparing);
  const loading = !!preparation?.loading;
  const order = (a: HexModel, b: HexModel) =>
    Number(b.selected) - Number(a.selected) || Number(b.installed) - Number(a.installed)
    || (a.wait_seconds ?? 99) - (b.wait_seconds ?? 99);
  const rest = models.filter((model) => !picks.some((pick) => pick.model === model));
  const also = rest.filter((model) => understands(model, speak)).sort(order);
  const foreign = rest.filter((model) => !understands(model, speak));
  const kept = foreign.filter((model) => model.installed || model.selected || downloading(model)).sort(order);
  const others = foreign.filter((model) => !kept.includes(model));

  const installed = models.filter((model) => model.installed);
  const used = installed.reduce((sum, model) => sum + (parseSize(model.size) ?? 0), 0);
  const summary = [
    `${installed.length} downloaded${used ? ` (${bytesLabel(used)})` : ""}`,
    diskFree != null && `${bytesLabel(diskFree)} free`,
  ].filter(Boolean).join(" · ");

  const speakName = speak === "auto" ? "any language" : languageName(speak);

  const remove = (model: HexModel) => showModal(
    <ConfirmModal
      strTitle={`Delete ${model.name}?`}
      strDescription={`Frees ${model.size}. You can download it again whenever you like.`}
      strOKButtonText="Delete"
      bDestructiveWarning
      onOK={async () => {
        await report(() => removeModel(model.id), `${model.name} deleted, ${model.size} freed`, "Couldn't delete the model");
        reloadModels();
      }}
    />,
  );

  const primary = (model: HexModel): Action | undefined => {
    if (downloading(model)) {
      return { label: loading ? "Cancel loading" : "Cancel download", run: async () => { await cancelModelDownload(); reloadModels(); } };
    }
    if (model.selected) return undefined;
    if (preparing && loading) {
      return { label: "Wait for the model to load", run: () => toast(`${preparation?.name ?? "A model"} is still loading. Try again when it's ready.`) };
    }
    if (preparing) return { label: "Wait for the download", run: () => toast("One download at a time. Cancel the one running to start another.") };
    return { label: model.installed ? `Use ${model.name}` : `Download ${model.size}`, run: () => choose(model) };
  };

  /** Deletes the model, where that is possible now. */
  const deletion = (model: HexModel) =>
    model.installed && !model.selected && !isFound(model) && !preparing ? () => remove(model) : undefined;

  const details = (model: HexModel) => showModal(
    <ModelDetails model={model} speak={speak} primary={primary(model)} onDelete={deletion(model)} />,
  );

  /** A, X and Y on a model's card or row, with their footer labels. */
  const actions = (model: HexModel) => {
    const action = primary(model) ?? { label: "Details", run: () => details(model) };
    const language = languageFor(model, speak);
    const inLanguage = language && language !== "auto" && !downloading(model) && !model.selected ? ` in ${languageName(language)}` : "";
    const onDelete = deletion(model);
    return {
      onActivate: action.run,
      onClick: action.run,
      onOKActionDescription: action.label + inLanguage,
      onSecondaryButton: onDelete,
      onSecondaryActionDescription: onDelete && "Delete",
      onOptionsButton: () => details(model),
      onOptionsActionDescription: "Details",
    };
  };

  const stateLabel = (model: HexModel) => (
    <StateLabel
      model={model}
      loading={downloading(model) && loading}
      received={downloading(model) ? state.hex.model.downloaded_bytes ?? 0 : undefined}
    />
  );

  const card = ({ model, role }: { model: HexModel; role: Role }, index: number) => (
    <Focusable
      key={model.id}
      className="hexdeck-item hexdeck-card"
      style={{
        padding: "12px 14px", display: "flex", flexDirection: "column", gap: "6px", minWidth: 0,
        border: `2px solid ${index === 0 ? COLORS.accent : "transparent"}`,
      }}
      {...actions(model)}
    >
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
        <span className="hexdeck-chip">{ROLE_LABELS[role]}</span>
        <InfoButton model={model} onClick={() => details(model)} />
      </div>
      <div style={{ fontWeight: 600, fontSize: "15px" }}>{model.name}</div>
      <div style={{ color: COLORS.muted, fontSize: "12px", flex: 1 }}>{model.description}</div>
      <div style={{ color: COLORS.muted, fontSize: "12px" }}>
        {[model.wait, languageCount(model), model.installed ? model.size : null].filter(Boolean).join(" · ")}
      </div>
      <div style={{ fontSize: "13px" }}>{stateLabel(model)}</div>
    </Focusable>
  );

  const row = (model: HexModel) => (
    <Focusable
      key={model.id}
      className="hexdeck-item"
      style={{
        display: "grid", gridTemplateColumns: "minmax(0, 1fr) 96px 104px 150px 24px", gap: "10px",
        alignItems: "center", padding: "8px 10px", fontSize: "13px", borderTop: "1px solid rgba(255,255,255,.08)",
      }}
      {...actions(model)}
    >
      <div style={{ minWidth: 0 }}>
        <div style={{ fontWeight: 600, fontSize: "14px" }}>{model.name}</div>
        <div style={{ color: COLORS.muted, fontSize: "12px" }}>{model.description || (isFound(model) ? "Found on this Deck, not tested by Hex" : "")}</div>
      </div>
      <span style={{ color: COLORS.muted }}>{model.wait ?? ""}</span>
      <span style={{ color: COLORS.muted }}>{languageCount(model)}</span>
      <div style={{ textAlign: "right" }}>{stateLabel(model)}</div>
      <InfoButton model={model} onClick={() => details(model)} />
    </Focusable>
  );

  return (
    <>
      <DropdownItem
        label="I speak"
        description={summary}
        menuLabel="The language you dictate in"
        rgOptions={Object.keys(guide).map((code) => ({
          data: code,
          label: code === "auto" ? "Any language (detect it)" : languageName(code),
        }))}
        selectedOption={speak}
        onChange={(option) => setSpeak(option.data)}
      />
      {state.hex.model.error && <Field label="Model problem" description={state.hex.model.error} />}

      {picks.length > 0 && (
        <>
          <Heading text={speak === "auto" ? "Recommended when it should detect the language" : `Recommended for ${speakName}`} />
          <Focusable
            flow-children="horizontal"
            style={{ display: "grid", gridTemplateColumns: `repeat(${Math.max(picks.length, 2)}, minmax(0, 1fr))`, gap: "12px" }}
          >
            {picks.map(card)}
          </Focusable>
        </>
      )}

      {also.length > 0 && (
        <>
          <Heading text={speak === "auto" ? `Other models that detect the language (${also.length})` : `Also understand ${speakName} (${also.length})`} />
          {also.map(row)}
        </>
      )}

      {kept.length > 0 && (
        <>
          <Heading text={`Downloaded, for other languages (${kept.length})`} />
          {kept.map(row)}
        </>
      )}

      {others.length > 0 && (
        <div style={{ marginTop: "18px" }}>
          <DialogButton onClick={() => setShowOthers(!showOthers)}>
            {showOthers ? "Hide models for other languages" : `Show ${others.length} models for other languages`}
          </DialogButton>
          {showOthers && <div style={{ marginTop: "8px" }}>{others.map(row)}</div>}
        </div>
      )}
    </>
  );
}
