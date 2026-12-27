// The calculation in plain words, beside the picture. Scrolling the text moves the picture to the boxes being described;
// clicking a box in the picture brings its step here. The text comes from the process (code, not Claude).
import { useEffect, useRef } from "react";
import type { StoryStep } from "../types";
import RichText from "./RichText";
import { FieldValue } from "./ui";

export default function StoryPanel({ steps, active, mark, jump, note, onStep, onNode, onMethod, onClose }: {
  steps: StoryStep[];
  /** The step being read, and the box in it that was clicked (if any). */
  active: string | null;
  mark: string | null;
  /** Changes when the text should scroll to the active step by itself. */
  jump: string;
  /** Caution shown with the figure ("Estimate, method not approved"). */
  note?: string | null;
  onStep: (id: string, how: "scroll" | "click") => void;
  onNode: (id: string) => void;
  onMethod: (id: string) => void;
  onClose: () => void;
}) {
  const box = useRef<HTMLElement>(null);
  const auto = useRef(false); // the text is scrolling by itself: do not take that for the reader moving on
  const quiet = useRef<ReturnType<typeof setTimeout>>();
  const settle = (ms: number) => {
    clearTimeout(quiet.current);
    quiet.current = setTimeout(() => { auto.current = false; }, ms);
  };
  const stepEls = () => [...(box.current?.querySelectorAll<HTMLElement>("[data-step]") ?? [])];

  useEffect(() => {
    const el = box.current;
    const step = stepEls().find((x) => x.dataset.step === active);
    if (!jump || !el || !step) return;
    auto.current = true;
    const calm = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    el.scrollTo({ top: step.offsetTop - 12, behavior: calm ? "auto" : "smooth" });
    settle(300);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [jump]);
  useEffect(() => () => clearTimeout(quiet.current), []);

  const onScroll = () => {
    const el = box.current;
    if (!el) return;
    if (auto.current) return settle(120);
    // The reading line runs from the top of the panel to its bottom as the text goes by, so every step gets its turn.
    const most = el.scrollHeight - el.clientHeight;
    const line = el.scrollTop + el.clientHeight * (most > 0 ? el.scrollTop / most : 0);
    const now = stepEls().filter((x) => x.offsetTop <= line + 1).pop() ?? stepEls()[0];
    if (now?.dataset.step && now.dataset.step !== active) onStep(now.dataset.step, "scroll");
  };
  const byHand = () => { auto.current = false; };
  const method = steps.find((s) => s.method)?.method;

  return (
    <aside className="panel story" aria-label="The calculation, step by step" tabIndex={0} ref={box}
      onScroll={onScroll} onWheel={byHand} onTouchMove={byHand} onKeyDown={byHand}>
      <button className="icon-btn panel-close" aria-label="Close the explanation" onClick={onClose}>×</button>
      <h2>Step by step</h2>
      <p className="muted small">Scroll down and the picture follows.</p>
      {method && (
        <button className="story-method" onClick={() => onMethod(method)}>
          {note && <span className="small">{note}</span>}
          <strong>Read the method on one page</strong>
        </button>
      )}
      <ol className="story-steps">
        {steps.map((s, i) => (
          <li key={s.id} data-step={s.id} className={s.id === active ? "on" : ""} aria-current={s.id === active ? "step" : undefined}>
            <h3><button className="story-title" onClick={() => onStep(s.id, "click")}><span className="story-n">{i + 1}</span>{s.title}</button></h3>
            {s.text && <RichText text={s.text} />}
            {s.lines.length > 0 && (
              <ul className="story-lines">
                {s.lines.map((l) => (
                  <li key={l.node}>
                    <button className={l.node === mark ? "marked" : ""} title="Open this step: rules, sources and questions" onClick={() => onNode(l.node)}>
                      <span className="story-what">{l.label}{l.how && <span className="story-how">{l.how}</span>}</span>
                      <span className="story-value"><FieldValue format="text" value={l.value} /></span>
                    </button>
                  </li>
                ))}
              </ul>
            )}
            {s.notes.map((x, j) => <div key={j} className="flag sev-gap">{x}</div>)}
          </li>
        ))}
      </ol>
    </aside>
  );
}
