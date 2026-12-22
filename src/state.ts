import { useCallback, useEffect, useRef, useState } from "react";

import {
  Choice,
  HexModel,
  languageName,
  Role,
  State,
  getHexSettings,
  getState,
  listModels,
  selectModel,
  setConfig,
  setHexSetting,
} from "./api";
import { report, toast } from "./common";

/** The picks per language, best first, from list_models. */
export type Guide = Record<string, [string, Role][]>;

export const isPreparing = (model: HexModel, preparing: string | null | undefined) =>
  !!preparing && (preparing === model.id || preparing === model.name);

/** What Hex is getting ready: the model, whether it only loads it (already downloaded) or downloads it, and what to call that. */
export type Preparation = { model?: HexModel; name: string; loading: boolean; title: string };

export const preparationOf = (state: State, models: HexModel[]): Preparation | null => {
  const id = state.hex.model.preparing;
  if (!id) return null;
  const model = models.find((candidate) => isPreparing(candidate, id));
  const name = model?.name ?? id;
  const loading = state.hex.preparation === "loading";
  return { model, name, loading, title: `${loading ? "Loading" : "Downloading"} ${name}…` };
};

/** The language to hand a model: the one you speak, where the model takes it. */
export const languageFor = (model: HexModel, speak: string) =>
  model.language_mode === "choice" && model.language_choices.includes(speak) ? speak : "";

/** Whether a model understands `speak` ("auto": it detects the language itself). */
export const understands = (model: HexModel, speak: string) =>
  speak === "auto"
    ? model.language_mode === "automatic" || model.language_choices.includes("auto")
    : model.supported_languages.includes(speak);

// Languages written in a script Typing can't produce: it types only what a
// US keyboard can (A-Z, digits, ASCII punctuation; typer.to_typeable).
const UNTYPEABLE = new Set([
  "zh", "yue", "ja", "ko", "ar", "hi", "bn", "ru", "uk", "el", "th", "fa", "he", "bg", "mk",
  "km", "ta", "ur", "ml", "te", "sr", "kn", "hy", "ne", "mn", "kk", "mr", "pa", "si", "ka",
  "be", "tg", "sd", "gu", "am", "yi", "lo", "ps", "sa", "my", "bo", "as", "tt", "ba",
]);

/** A warning when Typing can't type the language you speak, else "". */
export const typingWarning = (speak: string) =>
  UNTYPEABLE.has(speak) ? `Typing can't type ${languageName(speak)}; use Pasting` : "";

/**
 * Everything the panel and the settings page show: HexDeck's state (polled
 * every second), Hex's models and settings (reloaded when Hex starts or
 * is updated, and when a download ends), and the calls that change them.
 */
export function useHexDeck() {
  const [state, setState] = useState<State | null>(null);
  const [models, setModels] = useState<HexModel[]>([]);
  const [guide, setGuide] = useState<Guide>({});
  const [diskFree, setDiskFree] = useState<number | null>(null);
  const [hexSettings, setHexSettings] = useState<Record<string, unknown>>({});
  const [hexChoices, setHexChoices] = useState<Record<string, Choice[]>>({});
  const running = state?.hex.running ?? false;
  const version = state?.hex.version;

  const refresh = useCallback(async () => {
    try {
      setState(await getState());
    } catch (error) {
      console.error("HexDeck: get_state failed", error);
    }
  }, []);

  const reloadModels = useCallback(async () => {
    try {
      const answer = await listModels();
      if (answer.ok) {
        setModels(answer.models);
        setGuide(answer.recommendations ?? {});
        setDiskFree(answer.disk_free ?? null);
      }
      const settings = await getHexSettings();
      if (settings.ok) {
        setHexSettings(settings.settings);
        setHexChoices(settings.choices ?? {});
      }
    } catch (error) {
      console.error("HexDeck: loading Hex's models failed", error);
    }
    refresh();
  }, [refresh]);

  useEffect(() => {
    refresh();
    const timer = window.setInterval(refresh, 1000);
    return () => window.clearInterval(timer);
  }, [refresh]);

  // Models and Hex's settings come from the running Hex, and an updated one
  // has others.
  useEffect(() => {
    if (running) reloadModels();
  }, [running, version, reloadModels]);

  // A finished download changes what's installed.
  const preparing = state?.hex.model.preparing ?? null;
  const wasPreparing = useRef<string | null>(null);
  useEffect(() => {
    if (wasPreparing.current && !preparing) reloadModels();
    wasPreparing.current = preparing;
  }, [preparing, reloadModels]);

  const update = async (key: string, value: unknown) => {
    await report(() => setConfig(key, value), "", `Couldn't save ${key}`);
    refresh();
  };

  /** Change a Hex setting; a switch's true/false goes to Hex as on/off. */
  const updateHex = async (key: string, value: string | boolean) => {
    const setting = typeof value === "boolean" ? (value ? "on" : "off") : value;
    await report(() => setHexSetting(key, setting), "", `Hex didn't accept ${key}`);
    reloadModels();
  };

  const preparation = state ? preparationOf(state, models) : null;

  const selected = models.find((model) => model.selected) ?? models.find((model) => model.id === state?.hex.model.id);
  const saved = state?.hex.model.language ?? "";
  // Until you say what you speak, it's any language.
  const speak = state?.config.speak_language || "auto";

  const use = async (model: HexModel, language: string) => {
    const answer = await selectModel(model.id, language);
    if (!answer.ok) toast(answer.error ?? "Couldn't change the model");
    else if (answer.downloading) toast(`Downloading ${model.name}. You'll get a notification when it's ready.`);
    reloadModels();
  };

  /** Use a model (downloading it first if needed), in the language you speak. */
  const choose = (model: HexModel) => use(model, languageFor(model, speak));

  /** Say what you speak; the model in use hears about it if it takes a language. */
  const setSpeak = async (code: string) => {
    await update("speak_language", code);
    if (selected && languageFor(selected, code) && saved !== code) await use(selected, code);
  };

  return {
    state, models, guide, diskFree, hexSettings, hexChoices, selected, saved, speak, preparing, preparation,
    refresh, reloadModels, update, updateHex, choose, setSpeak,
  };
}

export type HexDeckData = ReturnType<typeof useHexDeck>;
/** The same, once the first state has arrived. */
export type Loaded = HexDeckData & { state: State };
