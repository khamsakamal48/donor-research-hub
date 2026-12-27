// A fact a researcher enters: any kind, or a preset one (the pay of a job without pay).
import { useState } from "react";
import { api } from "../api";
import { sourceLabel } from "../process";
import type { ProcessDef, Run } from "../types";
import FactForm from "./FactForm";
import { Modal } from "./ui";

export default function AddFact({ run, process, onClose, onDone, preset, title }: {
  run: Run; process: ProcessDef; onClose: () => void; onDone: () => void; preset?: { key: string; value?: unknown; currency?: string }; title?: string;
}) {
  const [key, setKey] = useState(preset?.key ?? process.fact_keys[0]?.key ?? "");
  const [currency, setCurrency] = useState(preset?.currency ?? "USD");
  const [quote, setQuote] = useState("");
  const [evid, setEvid] = useState<string>("");
  const def = process.fact_keys.find((k) => k.key === key);
  return (
    <Modal title={title ?? "Add a fact"} onClose={onClose} wide>
      {!preset && <label className="field">
        <span>Kind of fact</span>
        <select value={key} onChange={(e) => setKey(e.target.value)}>
          {process.fact_keys.map((k) => <option key={k.key} value={k.key}>{k.label}</option>)}
        </select>
      </label>}
      {def?.kind === "dict" && (
        <label className="field"><span>Currency code</span><input value={currency} onChange={(e) => setCurrency(e.target.value.toUpperCase())} /></label>
      )}
      <label className="field">
        <span>Where it comes from</span>
        <select value={evid} onChange={(e) => setEvid(e.target.value)}>
          <option value="">My own knowledge</option>
          {run.evidence.map((e) => <option key={e.id} value={e.id}>{sourceLabel(process, e.source)} · {e.title || e.url || e.id}</option>)}
        </select>
      </label>
      {evid && (
        <label className="field">
          <span>The sentence it is based on</span>
          <textarea rows={2} value={quote} onChange={(e) => setQuote(e.target.value)} />
        </label>
      )}
      <FactForm
        key={key}
        def={def}
        value={preset?.value}
        submit={preset ? "Add" : "Add fact"}
        onCancel={onClose}
        onSubmit={async (value) => {
          await api.post(`/api/runs/${run.id}/facts`, { key: def?.kind === "dict" ? `${key}.${currency.trim()}` : key, value, quote: quote || null, evidence_id: evid ? Number(evid) : null });
          onDone();
        }}
      />
    </Modal>
  );
}
