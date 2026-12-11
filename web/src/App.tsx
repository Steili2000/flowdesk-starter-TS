import React, { useEffect, useRef, useState } from "react";
import { parseSseChunk, type Quelle } from "./chatStream";

interface Anfrage {
  id: string;
  betreff: string;
  text: string;
  kategorie: string;
  prioritaet: string;
  status: string;
  erstellt_am?: string;
}

interface Freigabe {
  id: string;
  anfrage_id: string;
  aktion: string;
  entwurf: string;
  begruendung: string;
  status: string;
}

interface TriageErgebnis {
  kategorie: string;
  prioritaet: string;
  zusammenfassung: string;
  naechster_schritt: string;
  modell?: string;
  input_tokens: number;
  output_tokens: number;
  kosten_usd: number;
}

interface N8nErgebnis {
  ok: boolean;
  anfrage_id?: string;
  kategorie?: string;
  prioritaet?: string;
  zusammenfassung?: string;
  naechster_schritt?: string;
  routing_weg?: string;
  kosten_10k_usd?: number;
  quelle?: string;
  fehler?: string;
  hinweis?: string;
}

const KUNDEN_IDS =["K-101", "K-102", "K-103"];
// Anlagen aus den Seed-Verträgen (data/seed): NW-800 (K-101), SMG-4 (K-102), KZ-12 (K-103), KD-75 (K-104)
const ANLAGEN_IDS = ["NW-800-HH1", "SMG-4", "KZ-12", "KD-75"];
const STOERUNGSCODES = ["WP-E04", "NOT-AUS", "SM-12", "KD-75"];

export function App() {
  const [tab, setTab] = useState<"anfragen" | "chat" | "freigaben" | "melden">("anfragen");
  const [anfragen, setAnfragen] = useState<Anfrage[]>([]);
  const [freigaben, setFreigaben] = useState<Freigabe[]>([]);
  const [frage, setFrage] = useState("");
  const [chatAntwort, setChatAntwort] = useState("");
  const [chatStatus, setChatStatus] = useState("");
  const [quellen, setQuellen] = useState<Quelle[]>([]);
  const [laeuft, setLaeuft] = useState(false);
  const [fehler, setFehler] = useState("");
  const abortRef = useRef<AbortController | null>(null);

  const leereMeldung = () => ({
    kunde_id: "",
    anlage_id: "",
    stoerungscode: "",
    meldung: "",
    zeitstempel: new Date().toISOString(),
  });
  const [form, setForm] = useState(leereMeldung);
  const [meldeStatus, setMeldeStatus] = useState("");
  const [meldeFehler, setMeldeFehler] = useState("");
  const [sendet, setSendet] = useState(false);
  const idemKey = useRef<string>(crypto.randomUUID());

  const feldAendern = (feld: keyof ReturnType<typeof leereMeldung>, wert: string) => {
    setForm((prev) => ({ ...prev, [feld]: wert }));
    idemKey.current = crypto.randomUUID(); // geänderter Inhalt = neue Meldung
  };

  async function stoerungMelden(e: React.FormEvent) {
    e.preventDefault();
    if (sendet) return;
    setMeldeStatus("");
    setMeldeFehler("");
    const leer = Object.entries(form).filter(([, v]) => !v.trim()).map(([k]) => k);
    if (leer.length) {
      setMeldeFehler(`Bitte ausfüllen: ${leer.join(", ")}`);
      return;
    }
    setSendet(true);
    try {
      const res = await fetch("/api/webhooks/stoerung", {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          "x-idempotency-key": idemKey.current,
        },
        body: JSON.stringify({ ...form, zeitstempel: new Date().toISOString() }), // Zeitpunkt der Meldung, nicht des Seitenaufrufs
      });
      const daten = await res.json().catch(() => ({}));
      if (res.status === 401) {
        setMeldeFehler("Secret ungültig oder fehlt (WEBHOOK_SECRET der Umgebung prüfen).");
      } else if (!res.ok) {
        const d = daten?.detail ?? daten?.fehler ?? daten?.error;
        setMeldeFehler(`Fehler ${res.status}: ${typeof d === "string" ? d : "Meldung abgelehnt."}`);
      } else if (daten.duplikat) {
        setMeldeStatus(`Bereits verarbeitet: ${daten.anfrage_id} (Duplikat, nichts doppelt angelegt).`);
        datenLaden();
      } else {
        setMeldeStatus(`Angelegt: ${daten.anfrage_id} (Priorität: ${daten.prioritaet}).`);
        setForm(leereMeldung());
        idemKey.current = crypto.randomUUID();
        datenLaden();
      }
    } catch {
      setMeldeFehler("Verbindung zum FlowDesk-Backend fehlgeschlagen.");
    } finally {
      setSendet(false);
    }
  }

  // Web-UI → n8n KI-Brücke (Tag 04 Übung 4): Webhook-URL kommt fest aus VITE_N8N_WEBHOOK_URL (Umgebungsdatei, nie im Code).
  const n8nUrl = (import.meta.env.VITE_N8N_WEBHOOK_URL ?? "").trim();
  const [n8nForm, setN8nForm] = useState({ kunde_id: "K-101", anlage_id: "NW-800-HH1", betreff: "", text: "" });
  const [n8nSendet, setN8nSendet] = useState(false);
  const [n8nErgebnis, setN8nErgebnis] = useState<N8nErgebnis | null>(null);
  const [n8nFehler, setN8nFehler] = useState("");

  async function n8nSenden(e: React.FormEvent) {
    e.preventDefault();
    if (n8nSendet) return;
    setN8nFehler("");
    setN8nErgebnis(null);
    if (!/^https?:\/\//.test(n8nUrl)) {
      setN8nFehler("Keine gültige Webhook-URL: VITE_N8N_WEBHOOK_URL setzen und den Dev-Server neu starten.");
      return;
    }
    if (!n8nForm.text.trim()) {
      setN8nFehler("Bitte eine Nachricht eingeben.");
      return;
    }
    setN8nSendet(true);
    try {
      // Bewusst OHNE Content-Type-Header: text/plain = "einfacher" Request, kein CORS-Preflight.
      const res = await fetch(n8nUrl, { method: "POST", body: JSON.stringify(n8nForm) });
      const daten = (await res.json().catch(() => ({}))) as N8nErgebnis;
      if (res.status === 422) {
        setN8nFehler(`Briefschlitz blockiert: ${daten.fehler ?? "KI-Antwort entspricht nicht dem Schema."} (kein Ticket gespeichert)`);
      } else if (!res.ok || !daten.ok) {
        setN8nFehler(`Fehler ${res.status}: ${daten.fehler ?? "n8n-Workflow fehlgeschlagen."}${daten.hinweis ? " – " + daten.hinweis : ""}`);
      } else {
        setN8nErgebnis(daten);
        setN8nForm((prev) => ({ ...prev, betreff: "", text: "" }));
        datenLaden();
      }
    } catch {
      setN8nFehler("n8n nicht erreichbar (URL prüfen, Workflow aktiv? Test-URL nur nach 'Listen for test event').");
    } finally {
      setN8nSendet(false);
    }
  }

  const [triage, setTriage] = useState<Record<string, TriageErgebnis>>({});
  const [triageOffen, setTriageOffen] = useState<Record<string, boolean>>({});
  const [triageLaeuft, setTriageLaeuft] = useState<string | null>(null);
  const [triageFehler, setTriageFehler] = useState<Record<string, string>>({});

  async function triagieren(id: string) {
    if (triageLaeuft) return;
    setTriageLaeuft(id);
    setTriageFehler((prev) => ({ ...prev, [id]: "" }));
    try {
      const res = await fetch(`/api/anfragen/${encodeURIComponent(id)}/triage`, { method: "POST" });
      const daten = await res.json().catch(() => ({}));
      if (!res.ok) {
        const d = daten?.detail ?? daten?.fehler ?? daten?.error;
        setTriageFehler((prev) => ({
          ...prev,
          [id]: `Fehler ${res.status}: ${typeof d === "string" ? d : "Triage fehlgeschlagen."}`,
        }));
      } else {
        setTriage((prev) => ({ ...prev, [id]: daten as TriageErgebnis }));
        setTriageOffen((prev) => ({ ...prev, [id]: false }));
      }
    } catch {
      setTriageFehler((prev) => ({ ...prev, [id]: "Verbindung zum FlowDesk-Backend fehlgeschlagen." }));
    } finally {
      setTriageLaeuft(null);
    }
  }

  const [suche, setSuche] = useState("");
  const [filterStatus, setFilterStatus] = useState("");
  const [filterPrio, setFilterPrio] = useState("");
  const statusWerte = [...new Set(anfragen.map((a) => a.status))].sort();
  const prioWerte = [...new Set(anfragen.map((a) => a.prioritaet))].sort();
  const sucheNorm = suche.trim().toLowerCase();
  const [sortierung, setSortierung] = useState<"neu" | "alt" | "prio-hoch" | "prio-niedrig">("neu");
  const gefiltert = anfragen.filter(
    (a) =>
      (!filterStatus || a.status === filterStatus) &&
      (!filterPrio || a.prioritaet === filterPrio) &&
      (!sucheNorm || `${a.id} ${a.betreff} ${a.text}`.toLowerCase().includes(sucheNorm)),
  );
  const PRIO_RANG: Record<string, number> = { kritisch: 0, hoch: 1, normal: 2, niedrig: 3 };
  const rang = (p: string) => PRIO_RANG[p] ?? 99;
  const zeit = (a: Anfrage) => a.erstellt_am ?? "";
  const sortiert = [...gefiltert].sort((a, b) => {
    if (sortierung === "alt") return zeit(a).localeCompare(zeit(b));
    if (sortierung === "prio-hoch" || sortierung === "prio-niedrig") {
      const d = rang(a.prioritaet) - rang(b.prioritaet);
      if (d !== 0) return sortierung === "prio-hoch" ? d : -d;
    }
    return zeit(b).localeCompare(zeit(a));
  });
  const neueste = [...anfragen].sort((a, b) => zeit(b).localeCompare(zeit(a))).slice(0, 5);

  const datenLaden = () => {
    fetch("/api/anfragen").then((r) => r.json()).then(setAnfragen).catch(() => {});
    fetch("/api/freigaben").then((r) => r.json()).then(setFreigaben).catch(() => {});
  };

  useEffect(() => {
    datenLaden();
  }, []);

  async function chatSenden(e: React.FormEvent) {
    e.preventDefault();
    if (!frage.trim() || laeuft) return;
    setLaeuft(true);
    setFehler("");
    setChatAntwort("");
    setQuellen([]);
    setChatStatus("Verbinde mit FlowDesk…");

    const ctrl = new AbortController();
    abortRef.current = ctrl;
    try {
      const res = await fetch("/api/chat", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ nachrichten: [{ rolle: "kunde", text: frage }] }),
        signal: ctrl.signal,
      });
      if (!res.ok || !res.body) throw new Error(`HTTP ${res.status}`);
      const reader = res.body.getReader();
      const decoder = new TextDecoder();
      let buf = "";
      while (true) {
        const { done, value } = await reader.read();
        if (done) break;
        buf += decoder.decode(value, { stream: true });
        const teile = buf.split("\n\n");
        buf = teile.pop() || "";
        for (const t of teile) {
          const ev = parseSseChunk(t);
          if (!ev) continue;
          if (ev.typ === "status" && ev.text) setChatStatus(ev.text);
          if (ev.typ === "token" && ev.text) setChatAntwort((prev) => prev + ev.text);
          if (ev.typ === "quellen" && ev.quellen) setQuellen(ev.quellen);
          if (ev.typ === "done") setChatStatus("Antwort abgeschlossen.");
        }
      }
    } catch (err: any) {
      if (err?.name === "AbortError") setChatStatus("Ausgabe abgebrochen.");
      else setFehler("Verbindung zum FlowDesk-Backend fehlgeschlagen.");
    } finally {
      setLaeuft(false);
    }
  }

  async function entscheiden(id: string, status: "freigegeben" | "abgelehnt") {
    await fetch(`/api/freigaben/${id}/entscheiden`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ status }),
    });
    datenLaden();
  }

  return (
    <div className="shell">
      <header className="topbar">
        <div>
          <span className="kicker">NORDWERK SERVICE GMBH · KI ADVANCED II</span>
          <h1>FlowDesk Service-Plattform</h1>
        </div>
        <nav className="tabs" aria-label="Hauptnavigation">
          <button className={tab === "anfragen" ? "active" : ""} onClick={() => setTab("anfragen")}>Anfragen ({anfragen.length})</button>
          <button className={tab === "chat" ? "active" : ""} onClick={() => setTab("chat")}>KI-Chat & Wissen</button>
          <button className={tab === "freigaben" ? "active" : ""} onClick={() => setTab("freigaben")}>Freigaben ({freigaben.filter((f) => f.status === "offen").length})</button>
          <button className={tab === "melden" ? "active" : ""} onClick={() => setTab("melden")}>Störung melden</button>
        </nav>
      </header>

      <main className="content">
        {tab === "anfragen" && (
          <section className="grid">
            <div className="card" style={{ gridColumn: "1 / -1" }}>
              <div className="chat-form">
                <input value={suche} onChange={(e) => setSuche(e.target.value)} placeholder="Suche (ID, Betreff, Text)" aria-label="Anfragen durchsuchen" />
                <select value={filterStatus} onChange={(e) => setFilterStatus(e.target.value)} aria-label="Nach Status filtern">
                  <option value="">Alle Status</option>
                  {statusWerte.map((w) => <option key={w} value={w}>{w}</option>)}
                </select>
                <select value={filterPrio} onChange={(e) => setFilterPrio(e.target.value)} aria-label="Nach Priorität filtern">
                  <option value="">Alle Prioritäten</option>
                  {prioWerte.map((w) => <option key={w} value={w}>{w}</option>)}
                </select>
                <select value={sortierung} onChange={(e) => setSortierung(e.target.value as typeof sortierung)} aria-label="Sortierung">
                  <option value="neu">Neueste zuerst</option>
                  <option value="alt">Älteste zuerst</option>
                  <option value="prio-hoch">Priorität: höchste zuerst</option>
                  <option value="prio-niedrig">Priorität: niedrigste zuerst</option>
                </select>
              </div>
              <p className="status" aria-live="polite">{gefiltert.length} von {anfragen.length} Anfragen</p>
              {gefiltert.length === 0 && <p className="status">Keine Anfrage entspricht dem Filter.</p>}
            </div>
            {sortiert.map((a) => (
              <article key={a.id} className="card">
                <div className="meta-row">
                  <span className="badge">{a.id}</span>
                  <span className={`prio prio-${a.prioritaet}`}>{a.prioritaet}</span>
                </div>
                <h3>{a.betreff}</h3>
                <p>{a.text}</p>
                <button type="button" onClick={() => triagieren(a.id)} disabled={triageLaeuft !== null}>
                  {triageLaeuft === a.id ? "Läuft…" : triage[a.id] ? "Erneut triagieren" : "KI-Triage"}
                </button>
                {triageFehler[a.id] && <p className="error" role="alert">{triageFehler[a.id]}</p>}
                {triage[a.id] && (
                  <div className="triage">
                    <div className="triage-kompakt">
                      <span>
                        <strong>KI:</strong> {triage[a.id].kategorie}{" "}
                        <span className={`prio prio-${triage[a.id].prioritaet}`}>{triage[a.id].prioritaet}</span>
                      </span>
                      <button
                        type="button"
                        className="link-btn"
                        aria-expanded={!!triageOffen[a.id]}
                        aria-controls={`triage-${a.id}`}
                        onClick={() => setTriageOffen((prev) => ({ ...prev, [a.id]: !prev[a.id] }))}
                      >
                        {triageOffen[a.id] ? "Details ▴" : "Details ▾"}
                      </button>
                    </div>
                    {triageOffen[a.id] && (
                      <div id={`triage-${a.id}`}>
                        <p><strong>Zusammenfassung:</strong> {triage[a.id].zusammenfassung}</p>
                        <p><strong>Nächster Schritt:</strong> {triage[a.id].naechster_schritt}</p>
                        <p className="status">
                          Tokens: {triage[a.id].input_tokens} ein / {triage[a.id].output_tokens} aus · Kosten: ${Number(triage[a.id].kosten_usd).toFixed(4)}
                        </p>
                      </div>
                    )}
                  </div>
                )}
              </article>
            ))}
          </section>
        )}

        {tab === "chat" && (
          <section className="card">
            <div className="ai-notice">Hinweis gemäß EU AI Act (Art. 50): Du sprichst mit einem KI-gestützten Service-Assistenten. Alle Fachangaben werden mit Quellen belegt.</div>
            <form onSubmit={chatSenden} className="chat-form">
              <input
                value={frage}
                onChange={(e) => setFrage(e.target.value)}
                placeholder="Stelle eine Fachfrage (z. B. Was bedeutet Störungscode WP-E04?)"
                aria-label="Deine Frage an FlowDesk"
              />
              <button type="submit" disabled={laeuft}>Fragen</button>
              {laeuft && <button type="button" className="stop" onClick={() => abortRef.current?.abort()}>Stopp</button>}
            </form>
            {chatStatus && <p className="status">{chatStatus}</p>}
            {fehler && <p className="error" role="alert">{fehler}</p>}
            {chatAntwort && <div className="answer">{chatAntwort}</div>}
            {quellen.length > 0 && (
              <div className="sources">
                <strong>Belegte Quellen:</strong>
                <ul>
                  {quellen.map((q) => (
                    <li key={q.nr}>[{q.nr}] {q.titel} <code>({q.quelle})</code></li>
                  ))}
                </ul>
              </div>
            )}
          </section>
        )}

        {tab === "melden" && (
          <div style={{ display: "grid", gap: "16px" }}>
          <section className="card">
            <h3>Neue Meldung</h3>
            <form onSubmit={stoerungMelden} className="chat-form" style={{ flexDirection: "column", alignItems: "stretch" }}>
              <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(200px, 1fr))", gap: "12px" }}>
              <label>
                Kunden-ID
                <select value={form.kunde_id} onChange={(e) => feldAendern("kunde_id", e.target.value)}>
                  <option value="">Bitte wählen</option>
                  {KUNDEN_IDS.map((k) => <option key={k} value={k}>{k}</option>)}
                </select>
              </label>
              <label>
                Anlagen-ID
                <select value={form.anlage_id} onChange={(e) => feldAendern("anlage_id", e.target.value)}>
                  <option value="">Bitte wählen</option>
                  {ANLAGEN_IDS.map((a) => <option key={a} value={a}>{a}</option>)}
                </select>
              </label>
              <label>
                Störungscode
                <select value={form.stoerungscode} onChange={(e) => feldAendern("stoerungscode", e.target.value)}>
                  <option value="">Bitte wählen</option>
                  {STOERUNGSCODES.map((c) => <option key={c} value={c}>{c}</option>)}
                </select>
              </label>
              </div>
              <label>
                Meldung
                <textarea
                  value={form.meldung}
                  onChange={(e) => feldAendern("meldung", e.target.value)}
                  placeholder="Meldung"
                  rows={5}
                  style={{ padding: "10px", border: "1px solid var(--rule)", borderRadius: "6px", fontSize: "15px", fontFamily: "inherit", background: "#fff", resize: "vertical" }}
                />
              </label>
              <div style={{ display: "flex", gap: "12px" }}>
                <button type="submit" disabled={sendet}>Meldung senden</button>
                <button type="button" onClick={datenLaden}>Aktualisieren</button>
              </div>
            </form>
            {meldeStatus && <p className="status">{meldeStatus}</p>}
            {meldeFehler && <p className="error" role="alert">{meldeFehler}</p>}
          </section>

          <section className="card">
            <h3>Störung per Mail senden</h3>
            <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(320px, 1fr))", gap: "1.5rem", alignItems: "start" }}>
            <form onSubmit={n8nSenden} className="chat-form" style={{ flexDirection: "column", alignItems: "stretch" }}>
              <label>
                Kunden-ID
                <select value={n8nForm.kunde_id} onChange={(e) => setN8nForm((p) => ({ ...p, kunde_id: e.target.value }))}>
                  {KUNDEN_IDS.map((k) => <option key={k} value={k}>{k}</option>)}
                </select>
              </label>
              <label>
                Anlagen-ID
                <select value={n8nForm.anlage_id} onChange={(e) => setN8nForm((p) => ({ ...p, anlage_id: e.target.value }))}>
                  {ANLAGEN_IDS.map((a) => <option key={a} value={a}>{a}</option>)}
                </select>
              </label>
              <label>
                Betreff
                <input value={n8nForm.betreff} onChange={(e) => setN8nForm((p) => ({ ...p, betreff: e.target.value }))} placeholder="Betreff" />
              </label>
              <label>
                Nachricht
                <input value={n8nForm.text} onChange={(e) => setN8nForm((p) => ({ ...p, text: e.target.value }))} placeholder="Kundenmail / Störungsbeschreibung" />
              </label>
              <button type="submit" disabled={n8nSendet || !n8nUrl}>{n8nSendet ? "KI triagiert …" : "An n8n senden"}</button>
            </form>
            <div aria-live="polite">
            <h4>Ergebnis</h4>
            {!n8nErgebnis && !n8nFehler && <p className="status">{n8nSendet ? "KI triagiert …" : "Nach dem Senden erscheint hier das Ergebnis."}</p>}
            {n8nErgebnis && (
              <ul className="status" role="status" style={{ listStyle: "none", padding: 0, margin: 0, display: "grid", gap: "0.6rem" }}>
                <li><strong>Ticket:</strong> {n8nErgebnis.anfrage_id} angelegt</li>
                <li><strong>Priorität:</strong> <span className={`prio prio-${n8nErgebnis.prioritaet}`}>{n8nErgebnis.prioritaet}</span></li>
                <li><strong>Kategorie:</strong> {n8nErgebnis.kategorie}</li>
                <li><strong>Weg:</strong> {n8nErgebnis.routing_weg}</li>
                <li><strong>Zusammenfassung:</strong> {n8nErgebnis.zusammenfassung}</li>
                <li><strong>Nächster Schritt:</strong> {n8nErgebnis.naechster_schritt}</li>
                {n8nErgebnis.kosten_10k_usd !== undefined && <li><strong>Kosten pro 10.000 Anfragen:</strong> {n8nErgebnis.kosten_10k_usd} USD</li>}
              </ul>
            )}
            {n8nFehler && <p className="error" role="alert">{n8nFehler}</p>}
            </div>
            </div>
          </section>

          <section className="card">
            <h3>Statusliste</h3>
            <p className="status">Die fünf zuletzt gemeldeten Anfragen. Alle Tickets findest du im Tab „Anfragen".</p>
            {neueste.map((a) => (
              <div key={a.id} className="status-zeile">
                <span className="badge">{a.id}</span>
                <span>{a.betreff}</span>
                <span className="status">{a.status}</span>
                <span className={`prio prio-${a.prioritaet}`}>{a.prioritaet}</span>
              </div>
            ))}
          </section>
          </div>
        )}

        {tab === "freigaben" && (
          <section className="grid">
            {freigaben.length === 0 && <p className="status">Aktuell liegen keine offenen Freigaben vor.</p>}
            {freigaben.map((f) => (
              <article key={f.id} className="card">
                <div className="meta-row">
                  <span className="badge">{f.id} · {f.aktion}</span>
                  <span className="status">{f.status}</span>
                </div>
                <p><strong>Begründung:</strong> {f.begruendung}</p>
                <pre className="code">{f.entwurf}</pre>
                {f.status === "offen" && (
                  <div className="actions">
                    <button onClick={() => entscheiden(f.id, "freigegeben")}>Freigeben</button>
                    <button className="stop" onClick={() => entscheiden(f.id, "abgelehnt")}>Ablehnen</button>
                  </div>
                )}
              </article>
            ))}
          </section>
        )}
      </main>
    </div>
  );
}
