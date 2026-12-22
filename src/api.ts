import { callable } from "@decky/api";

export type Answer = { ok: boolean; error?: string; message?: string; [key: string]: unknown };

export type Ending = "none" | "space" | "enter" | "custom";

export type Config = {
  enabled: boolean;
  binding: string[];
  trigger_mode: "hold" | "toggle";
  output: "paste" | "type";
  /** What follows the inserted text. */
  ending: Ending;
  /** The "custom" ending: what a US keyboard types (A–Z, digits, ASCII punctuation), as the virtual keyboard types it. */
  ending_text: string;
  /** "" until chosen (the panel then follows Hex's saved language), "auto", or a language code. */
  speak_language: string;
  min_hold_ms: number;
  display: string;
  hide_hex_pill: boolean;
  notifications: boolean;
  hex_path: string;
};

export type HexModelReport = {
  id?: string;
  name?: string;
  language?: string;
  installed?: boolean;
  preparing?: string | null;
  downloaded_bytes?: number;
  error?: string | null;
};

export type State = {
  version: string;
  config: Config;
  session: { kind: "gamescope" | "desktop"; display: string | null; reason: string };
  hex: {
    installed: boolean;
    path: string | null;
    version: string | null;
    running: boolean;
    owned: boolean;
    external: boolean;
    service_error: string;
    listener: string;
    capture: string;
    model: HexModelReport;
    /** While model.preparing: "loading" a model already downloaded into memory, or "downloading" one. */
    preparation?: "loading" | "downloading" | "";
    log: string;
    /** Bytes Hex holds in memory, when it says. */
    memory?: number | null;
    /** current | checking | available | unavailable, when it says. */
    update?: string;
    /** Whether updateHex can install that update. */
    updatable?: boolean;
  };
  controller: { device: string | null; error: string; held: string[] };
  install: { state: "idle" | "running" | "done" | "failed"; stage: string; error: string; version: string; received: number; total: number };
  phase: "idle" | "recording" | "transcribing";
  last_text: string;
  last_error: string;
  keyboard_shortcuts: { value: string; label: string }[];
};

export type HexModel = {
  id: string;
  name: string;
  languages: string[];
  size: string;
  installed: boolean;
  selected: boolean;
  streams?: boolean;
  /** download | hex | imported | found: owner/name@rev */
  source?: string;
  /** automatic: the model hears the language itself and has no setting;
   *  choice: the language goes to the model ("auto" where it detects);
   *  fixed: one language. Added by HexDeck's backend (languages.py). */
  language_mode: "automatic" | "choice" | "fixed";
  detects_language: boolean | null;
  language_choices: string[];
  /** Every language it understands, in Hex's Settings order ("*" spelled
   *  out), whatever its setting. */
  supported_languages: string[];
  /** Hex's picker line for it; empty for a model Hex has none for (catalog.py). */
  description: string;
  /** The wait on a Steam Deck after 30 s of talking, HexDeck's estimate:
   *  "No wait" / "Under 1 s wait" / "1 s wait" / "5–10 s wait"; null when unknown. */
  wait: string | null;
  /** The high end of that wait in seconds, for sorting. */
  wait_seconds?: number | null;
  /** Whether the model reads Hex's vocabulary: prompt | bias | none, when Hex says. */
  vocabulary?: string;
};

/** The picks per language (catalog.py), best first, with their badge. */
export type Role = "recommended" | "fastest" | "most_accurate" | "vocabulary" | "most_languages";

export type ModelList = Answer & {
  models: HexModel[];
  language_names?: Record<string, string>;
  recommendations?: Record<string, [string, Role][]>;
  /** Free bytes where Hex keeps its models. */
  disk_free?: number | null;
};

export type Choice = { value: string; label: string };

export const ROLE_LABELS: Record<Role, string> = {
  recommended: "Recommended",
  fastest: "Fastest",
  most_accurate: "Most accurate",
  vocabulary: "Reads your vocabulary",
  most_languages: "Most languages",
};

export type Capture = { phase: "release" | "listening" | "holding" | "captured" | "cancelled"; buttons: string[]; error: string };

export type HexEvent = {
  kind: "recording" | "transcribing" | "done" | "nothing" | "cancelled" | "error" | "installed" | "binding" | "model_ready";
  name?: string;
  notify: boolean;
  message?: string;
  text?: string;
  dropped?: number;
  version?: string;
  buttons?: string[];
};

export const getState = callable<[], State>("get_state");
export const setConfig = callable<[key: string, value: unknown], Answer>("set_config");

/** Hex's names for its language codes, from the last model list. */
let hexLanguageNames: Record<string, string> = {};
const listModelsRaw = callable<[], ModelList>("list_models");
/** Hex's models; also remembers Hex's language names for languageName. */
export const listModels = async (): Promise<ModelList> => {
  const answer = await listModelsRaw();
  if (answer.language_names) hexLanguageNames = answer.language_names;
  return answer;
};
export const selectModel = callable<[modelId: string, language: string], Answer & { downloading?: boolean }>("select_model");
export const removeModel = callable<[modelId: string], Answer>("remove_model");
export const cancelModelDownload = callable<[], Answer>("cancel_model_download");
export const getHexSettings = callable<[], Answer & { settings: Record<string, unknown>; choices?: Record<string, Choice[]> }>("get_hex_settings");
export const pasteLast = callable<[], Answer>("paste_last");
export const getVocabulary = callable<[], Answer & { terms: string[] }>("get_vocabulary");
export const addVocabulary = callable<[term: string], Answer>("add_vocabulary");
export const removeVocabulary = callable<[term: string], Answer>("remove_vocabulary");
export const setHexSetting = callable<[key: string, value: string], Answer>("set_hex_setting");
export const installHex = callable<[], Answer>("install_hex");
export const updateHex = callable<[], Answer>("update_hex");
export const takeOverHex = callable<[], Answer>("take_over_hex");
export const restartHex = callable<[], Answer>("restart_hex");
export const testDictation = callable<[seconds: number], Answer & { text?: string }>("test_dictation");
export const startBindingCapture = callable<[], Capture>("start_binding_capture");
export const getBindingCapture = callable<[], Capture | null>("get_binding_capture");
export const cancelBindingCapture = callable<[], void>("cancel_binding_capture");

export const bindingLabel = (buttons: string[]) => (buttons.length ? buttons.join(" + ") : "None");

const megabytes = (bytes: number) => `${(bytes / 1048576).toFixed(0)} MB`;

/** "412 MB" / "21 GB", in the decimal units Hex's sizes use. */
export const bytesLabel = (bytes: number) =>
  bytes >= 1e9 ? `${(bytes / 1e9).toFixed(bytes >= 1e10 ? 0 : 1)} GB` : `${Math.round(bytes / 1e6)} MB`;

/** "German" / "25 languages". */
export const languageCount = ({ supported_languages: codes }: HexModel): string =>
  codes.length === 1 ? languageName(codes[0]) : `${codes.length} languages`;

/** "478 MB" / "1.6 GB" -> bytes. */
export const parseSize = (size: string): number | null => {
  const match = /([\d.]+)\s*(KB|MB|GB)/i.exec(size || "");
  if (!match) return null;
  const unit = { KB: 1e3, MB: 1e6, GB: 1e9 }[match[2].toUpperCase() as "KB" | "MB" | "GB"];
  return parseFloat(match[1]) * unit;
};

const percent = (part: number, whole: number) => Math.min(100, Math.max(0, (part / whole) * 100));

/** How far a download is: a percentage (null while the total isn't known), and the line to show. */
export type Progress = { progress: number | null; detail: string };

export const installProgress = ({ received, total }: State["install"]): Progress => ({
  progress: total ? percent(received, total) : null,
  detail: total ? `${megabytes(received)} of ${megabytes(total)}` : "",
});

export const modelProgress = (model: HexModel | undefined, received = 0): Progress => {
  const total = model ? parseSize(model.size) : null;
  if (!model || !total) return { progress: null, detail: megabytes(received) };
  const progress = percent(received, total);
  return { progress, detail: `${megabytes(received)} of ${model.size} · ${progress.toFixed(0)}%` };
};

/** Hex's language codes, with Hex's own name, else the browser's. */
export const languageName = (code: string): string => {
  if (code === "auto") return "Automatic";
  if (hexLanguageNames[code]) return hexLanguageNames[code];
  try {
    const names = new Intl.DisplayNames(["en"], { type: "language" });
    return names.of(code) || code;
  } catch {
    return code;
  }
};
