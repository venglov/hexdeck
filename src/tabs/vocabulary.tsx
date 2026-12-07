import { ButtonItem, DialogButton, Focusable, ModalRoot, showModal } from "@decky/ui";
import { useEffect, useRef, useState } from "react";
import { BsTrash } from "react-icons/bs";

import { addVocabulary, getVocabulary, removeVocabulary } from "../api";
import { COLORS, InputRow, STYLES } from "../common";
import { Loaded } from "../state";

const wordCount = (count: number) => (count === 1 ? "1 word" : `${count} words`);

/** What the model in use does with the vocabulary. */
function vocabularyNote(data: Loaded): string {
  const model = data.selected;
  if (!model || !model.vocabulary) return "Names and terms for Hex to recognize, like characters and places. Not every model reads them.";
  if (model.vocabulary === "none") return `${model.name} doesn't read the vocabulary; a model marked "Reads your vocabulary" does.`;
  return `${model.name} reads these names and terms.`;
}

/**
 * The vocabulary editor: a field to add a word (A on it opens Steam's
 * keyboard), then one row per word. A or X on a row asks "press again to
 * remove", and a second press within a few seconds removes it, so a stray A
 * while scrolling the list loses nothing; B closes. `onChange` gets the list
 * after every change.
 */
function VocabularyModal({ initial, note, onChange, closeModal }: {
  initial: string[] | null;
  note: string;
  onChange: (terms: string[]) => void;
  closeModal?: () => void;
}) {
  const [terms, setTerms] = useState<string[] | null>(initial);
  const [draft, setDraft] = useState("");
  const [problem, setProblem] = useState("");
  // The word a first press asked about, and when: a second press removes it.
  const [armed, setArmed] = useState<string | null>(null);
  const armedAt = useRef(0);
  useEffect(() => {
    if (!armed) return;
    const timer = setTimeout(() => setArmed(null), 4000);
    return () => clearTimeout(timer);
  }, [armed]);

  const load = async () => {
    const answer = await getVocabulary();
    if (!answer.ok) return setProblem(answer.error ?? "Hex didn't list its vocabulary");
    setTerms(answer.terms);
    onChange(answer.terms);
  };
  // The Text tab's row has listed them already, unless that failed.
  useEffect(() => { if (initial === null) load(); }, []);

  const add = async () => {
    const term = draft.trim();
    if (!term) return setProblem("Type a word or a name first");
    if (terms?.some((known) => known.toLowerCase() === term.toLowerCase())) {
      return setProblem(`${term} is already in the vocabulary`);
    }
    const answer = await addVocabulary(term);
    if (!answer.ok) return setProblem(answer.error ?? "Hex didn't take that term");
    setDraft("");
    setProblem("");
    load();
  };

  const remove = async (term: string) => {
    setArmed(null);
    const answer = await removeVocabulary(term);
    setProblem(answer.ok ? "" : answer.error || `Couldn't remove ${term}`);
    load();
  };

  const row = (term: string) => {
    const asking = armed === term;
    const run = () => {
      if (!asking) {
        armedAt.current = Date.now();
        return setArmed(term);
      }
      // One press can reach both onActivate and onClick: only a later one confirms.
      if (Date.now() - armedAt.current > 300) remove(term);
    };
    return (
      <Focusable
        key={term}
        className="hexdeck-item"
        style={{
          display: "flex", alignItems: "center", gap: "10px", padding: "8px 10px",
          borderTop: "1px solid rgba(255,255,255,.08)",
        }}
        onActivate={run}
        onClick={run}
        onOKActionDescription={asking ? "Remove" : "Remove…"}
        onSecondaryButton={run}
        onSecondaryActionDescription={asking ? "Remove" : "Remove…"}
      >
        <span style={{ flex: 1, minWidth: 0, overflowWrap: "anywhere", fontSize: "15px" }}>{term}</span>
        {asking
          ? <span style={{ color: COLORS.warn, fontSize: "13px" }}>Press again to remove</span>
          : <span aria-hidden style={{ color: COLORS.muted, display: "inline-flex" }}><BsTrash /></span>}
      </Focusable>
    );
  };

  return (
    <ModalRoot closeModal={closeModal} onCancel={closeModal}>
      <style>{STYLES}</style>
      <div style={{ fontSize: "20px", fontWeight: 600, marginBottom: "4px" }}>
        Vocabulary{terms ? ` · ${wordCount(terms.length)}` : ""}
      </div>
      <div style={{ color: COLORS.muted, fontSize: "13px", marginBottom: "12px" }}>{note}</div>
      <InputRow
        value={draft}
        placeholder="A name or a term, like Novigrad"
        button="Add"
        onChange={(value) => { setDraft(value); setProblem(""); }}
        onSubmit={add}
      />
      <div style={{ minHeight: "18px", margin: "6px 0", fontSize: "13px", color: COLORS.warn }}>{problem}</div>
      {terms === null && !problem && <div style={{ color: COLORS.muted, padding: "8px 10px" }}>Loading…</div>}
      {terms?.length === 0 && (
        <div style={{ color: COLORS.muted, fontSize: "13px", padding: "14px 10px", borderTop: "1px solid rgba(255,255,255,.08)" }}>
          No words yet. Add the names Hex keeps getting wrong: characters, places, teammates, game terms.
        </div>
      )}
      {terms && terms.length > 0 && <div>{terms.map(row)}</div>}
      <Focusable flow-children="horizontal" style={{ display: "flex", justifyContent: "flex-end", marginTop: "14px" }}>
        <DialogButton style={{ width: "auto", minWidth: "120px" }} onClick={closeModal}>Done</DialogButton>
      </Focusable>
    </ModalRoot>
  );
}

/** The Text tab's one row for Hex's vocabulary; the words themselves are in a modal. */
export function Vocabulary({ data }: { data: Loaded }) {
  const [terms, setTerms] = useState<string[] | null>(null);
  const [problem, setProblem] = useState("");

  useEffect(() => {
    getVocabulary().then((answer) => {
      if (answer.ok) setTerms(answer.terms);
      else setProblem(answer.error ?? "Hex didn't list its vocabulary");
    });
  }, []);

  const note = vocabularyNote(data);
  const open = () => showModal(<VocabularyModal initial={terms} note={note} onChange={setTerms} />);

  return (
    <ButtonItem
      label={terms ? `Vocabulary · ${wordCount(terms.length)}` : "Vocabulary"}
      description={problem || note}
      onClick={open}
    >
      {terms?.length ? "Edit" : "Add words"}
    </ButtonItem>
  );
}
