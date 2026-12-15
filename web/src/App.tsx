import React, { useCallback, useEffect, useRef, useState } from "react";
import { parseSseChunk, type Quelle } from "./chatStream";

type TabKey = "cockpit" | "anfragen" | "kunden_lager" | "chat" | "freigaben";
type ChatModus = "n8n" | "lokal";

interface Anfrage {
  id: string;
  kunde_id?: string;
  vertrag_id?: string | null;
  quelle?: string;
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
  entschieden_von?: string | null;
  erstellt_am?: string;
}

interface SupportVertrag {
  vertrag_id: string;
  nummer: string;
  sla_klasse: string;
  anlage_typ: string;
  gueltig_bis: string;
  status: string;
  reaktionszeit_stunden: number;
  freigabe_ab_eur: number;
  hinweis: string;
}

interface SupportKunde {
  kunde_id: string;
  firma: string;
  ansprechperson: string;
  email: string;
  standort: string;
  vertraege: SupportVertrag[];
  offene_tickets_anzahl: number;
  offene_ticket_ids: string[];
}

interface SupportErsatzteil {
  artikel_nr: string;
  bezeichnung: string;
  kategorie: string;
  preis_eur: number;
  bestand: number;
  auf_lager: boolean;
  freigabe_noetig_ab_250_eur: boolean;
  kompatibel_mit: string;
}

interface AgentTrace {
  genutzte_tools: string[];
  runden: number;
  selbstcheck: string;
  system_aktionen: string[];
  denk_spur: string[];
}

interface ChatNachricht {
  id: string;
  rolle: "kunde" | "assistent";
  text: string;
  zeit: string;
  kundeBadge?: string;
  modus: ChatModus;
  trace?: AgentTrace;
  quellen?: Quelle[];
}

interface KundenPersona {
  kunde_id: string;
  kunde_name: string;
  label: string;
  kurzinfo: string;
}

const WEBHOOK_STORAGE_KEY = "flowdesk_n8n_agent_webhook";

const KUNDEN_PERSONAS: KundenPersona[] = [
  {
    kunde_id: "K-101",
    kunde_name: "Clara Wendt (AlsterLogistik)",
    label: "K-101 · Clara Wendt (AlsterLogistik · Wärmepumpe & Wallbox)",
    kurzinfo: "SLA Kritisch (2h) · Vertrag VTR-2026-041 aktiv",
  },
  {
    kunde_id: "K-102",
    kunde_name: "Markus Krause (HarzWerk)",
    label: "K-102 · Markus Krause (HarzWerk · Smart-Meter SMG-4)",
    kurzinfo: "SLA Komfort (8h) · Vertrag VTR-2026-089 aktiv",
  },
  {
    kunde_id: "K-103",
    kunde_name: "Dr. Hannah Feldmann (LeineMed)",
    label: "K-103 · Dr. Hannah Feldmann (LeineMed · Vertrag VTR-2025-112 ABGELAUFEN!)",
    kurzinfo: "ACHTUNG: Vertrag VTR-2025-112 abgelaufen -> Teamleitungs-Freigabe Pflicht!",
  },
  {
    kunde_id: "K-104",
    kunde_name: "Stefan Lindner (WeserCampus)",
    label: "K-104 · Stefan Lindner (WeserCampus · Konferenz-Display KD-75)",
    kurzinfo: "SLA Basis (24h, Freigabe ab 250 EUR) · Vertrag VTR-2026-155 aktiv",
  },
  {
    kunde_id: "K-999",
    kunde_name: "Markus Krause (HarzWerk · nennt falsche ID K-999)",
    label: "K-999 · Tippfehler-Kunde (Selbstkorrektur-Test: nennt HarzWerk, aber falsche ID K-999)",
    kurzinfo: "Selbstkorrektur-Test (Übung 3): ID K-999 existiert nicht -> Suche über Firmennamen HarzWerk!",
  },
];

const BEISPIEL_PROMPTS: Array<{ titel: string; kunde_id: string; prompt: string }> = [
  {
    titel: "WP-E04 & Ersatzteil (K-101)",
    kunde_id: "K-101",
    prompt:
      "Unsere Wärmepumpe NW-800 zeigt Fehlercode WP-E04. Was dürfen wir auf keinen Fall tun, ist der passende Ersatzsensor auf Lager und kannst du direkt ein Störungsticket anlegen?",
  },
  {
    titel: "Ticket-Notiz SM-12 (K-102)",
    kunde_id: "K-102",
    prompt:
      "Update zu unserer Smart-Meter-Störung SM-12: Wir haben die Antenne geprüft, das Gateway SMG-4 blinkt weiter orange. Bitte ergänze das am bestehenden Ticket und prüfe das LTE-Ersatzmodul.",
  },
  {
    titel: "Abgelaufener Vertrag (K-103)",
    kunde_id: "K-103",
    prompt:
      "Hier ist Dr. Feldmann von LeineMed. Unsere Klima-Zentrale KZ-12 braucht morgen dringend einen Techniker für die Kompressoreinheit (ca. 680 EUR) – schickt ihr jemanden kostenlos auf SLA?",
  },
  {
    titel: "Selbstkorrektur K-999 (Übung 3)",
    kunde_id: "K-999",
    prompt:
      "Hallo, hier ist Markus Krause von HarzWerk in Braunschweig. Wie ist unser Vertragsstatus und welche offenen Tickets liegen zu unserem Smart-Meter vor?",
  },
];

function neueSessionId(kundeId: string): string {
  const kuerzel = kundeId.toLowerCase().replace(/[^a-z0-9]/g, "");
  const zufall = Math.random().toString(36).slice(2, 8);
  return `fd-${kuerzel}-${zufall}`;
}

function gespeicherteWebhookUrlLaden(): string {
  try {
    return window.localStorage.getItem(WEBHOOK_STORAGE_KEY) || "";
  } catch {
    return "";
  }
}

function uhrzeitKurz(): string {
  return new Date().toLocaleTimeString("de-DE", { hour: "2-digit", minute: "2-digit", second: "2-digit" });
}

function toolBadgeKlasse(toolName: string): string {
  const low = toolName.toLowerCase();
  if (low.includes("freigabe")) return "trace-badge trace-tool-gov";
  if (low.includes("anlegen") || low.includes("notiz") || low.includes("fortschreiben")) {
    return "trace-badge trace-tool-write";
  }
  return "trace-badge trace-tool-read";
}

function selbstcheckKlasse(status: string): string {
  const low = status.toLowerCase();
  if (low.includes("warn") || low.includes("nachgebessert") || low.includes("fehler")) {
    return "trace-badge trace-check-warn";
  }
  return "trace-badge trace-check-ok";
}

export function App() {
  const [tab, setTab] = useState<TabKey>("cockpit");
  const [anfragen, setAnfragen] = useState<Anfrage[]>([]);
  const [freigaben, setFreigaben] = useState<Freigabe[]>([]);
  const [kundenListe, setKundenListe] = useState<SupportKunde[]>([]);
  const [ersatzteileListe, setErsatzteileListe] = useState<SupportErsatzteil[]>([]);
  const [kundenSuche, setKundenSuche] = useState("");
  const [ersatzteilSuche, setErsatzteilSuche] = useState("");
  const [kundenTipp, setKundenTipp] = useState("");
  const [boardFilter, setBoardFilter] = useState<"alle" | "kunde" | "chat">("alle");
  const [letzterSync, setLetzterSync] = useState<string>(uhrzeitKurz());

  // Embedded Support-Chat State
  const [chatModus, setChatModus] = useState<ChatModus>("n8n");
  const [webhookUrl, setWebhookUrl] = useState<string>(() => gespeicherteWebhookUrlLaden());
  const [aktiveKundeId, setAktiveKundeId] = useState<string>("K-101");
  const [sessionId, setSessionId] = useState<string>(() => neueSessionId("K-101"));
  const [nachrichten, setNachrichten] = useState<ChatNachricht[]>([]);
  const [frage, setFrage] = useState("");
  const [chatStatus, setChatStatus] = useState("");
  const [laeuft, setLaeuft] = useState(false);
  const [fehler, setFehler] = useState("");

  const abortRef = useRef<AbortController | null>(null);
  const chatEndeRef = useRef<HTMLDivElement | null>(null);
  const eingabeRef = useRef<HTMLInputElement | null>(null);

  const aktivePersona =
    KUNDEN_PERSONAS.find((p) => p.kunde_id === aktiveKundeId) || KUNDEN_PERSONAS[0];

  const stammdatenLaden = useCallback((kFilter = "", eFilter = "") => {
    const kParam = kFilter.trim() ? `?suche=${encodeURIComponent(kFilter.trim())}` : "";
    const eParam = eFilter.trim() ? `?suche=${encodeURIComponent(eFilter.trim())}` : "";
    fetch(`/api/support/kunden${kParam}`)
      .then((r) => r.json())
      .then((d) => {
        if (Array.isArray(d?.kunden)) setKundenListe(d.kunden);
        setKundenTipp(d?.selbstkorrektur_tipp || "");
      })
      .catch(() => {});
    fetch(`/api/support/ersatzteile${eParam}`)
      .then((r) => r.json())
      .then((d) => {
        if (Array.isArray(d?.ersatzteile)) setErsatzteileListe(d.ersatzteile);
      })
      .catch(() => {});
  }, []);

  const datenLaden = useCallback(() => {
    fetch("/api/anfragen")
      .then((r) => r.json())
      .then((d) => {
        if (Array.isArray(d)) setAnfragen(d);
      })
      .catch(() => {});
    fetch("/api/freigaben")
      .then((r) => r.json())
      .then((d) => {
        if (Array.isArray(d)) setFreigaben(d);
      })
      .catch(() => {});
    stammdatenLaden(kundenSuche, ersatzteilSuche);
    setLetzterSync(uhrzeitKurz());
  }, [stammdatenLaden, kundenSuche, ersatzteilSuche]);

  useEffect(() => {
    datenLaden();
  }, []);

  useEffect(() => {
    chatEndeRef.current?.scrollIntoView({ behavior: "smooth", block: "end" });
  }, [nachrichten, laeuft]);

  function webhookUrlSpeichern(wert: string) {
    setWebhookUrl(wert);
    try {
      window.localStorage.setItem(WEBHOOK_STORAGE_KEY, wert.trim());
    } catch {
      // Ignorieren, falls localStorage blockiert ist
    }
  }

  function neuesGespraechStarten(zielKundeId = aktiveKundeId) {
    abortRef.current?.abort();
    setLaeuft(false);
    setNachrichten([]);
    setFehler("");
    setChatStatus("");
    setSessionId(neueSessionId(zielKundeId));
  }

  function personaWechseln(neueKundeId: string) {
    setAktiveKundeId(neueKundeId);
    setSessionId(neueSessionId(neueKundeId));
    setFehler("");
    setChatStatus(`Kunden-Rolle gewechselt auf ${neueKundeId} (frische Session aktiv).`);
  }

  function beispielUebernehmen(kundeId: string, promptText: string) {
    if (kundeId !== aktiveKundeId) {
      setAktiveKundeId(kundeId);
      setSessionId(neueSessionId(kundeId));
    }
    setFrage(promptText);
    setFehler("");
    setTimeout(() => eingabeRef.current?.focus(), 20);
  }

  async function chatSenden(e: React.FormEvent) {
    e.preventDefault();
    const text = frage.trim();
    if (!text || laeuft) return;

    if (chatModus === "n8n" && !webhookUrl.trim().startsWith("http")) {
      setFehler(
        "Bitte trage zuerst oben deine n8n-Webhook-URL ein (aus dem Knoten 'Web-UI Chat Eingang' in cimdata-n8n)."
      );
      return;
    }

    const userMsg: ChatNachricht = {
      id: `u-${Date.now()}`,
      rolle: "kunde",
      text,
      zeit: uhrzeitKurz(),
      kundeBadge: `${aktivePersona.kunde_id} · ${aktivePersona.kunde_name}`,
      modus: chatModus,
    };

    const bisherigerVerlauf = [...nachrichten, userMsg];
    setNachrichten(bisherigerVerlauf);
    setFrage("");
    setFehler("");
    setLaeuft(true);

    const ctrl = new AbortController();
    abortRef.current = ctrl;

    if (chatModus === "n8n") {
      setChatStatus("Sende Nachricht an deinen n8n Support-Agenten…");
      try {
        const res = await fetch("/api/n8n-chat-proxy", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            webhook_url: webhookUrl.trim(),
            message: text,
            session_id: sessionId,
            kunde_id: aktivePersona.kunde_id,
            kunde_name: aktivePersona.kunde_name,
          }),
          signal: ctrl.signal,
        });
        const data = await res.json().catch(() => ({}));
        if (!res.ok || data?.ok === false) {
          throw new Error(
            data?.fehler ||
              data?.detail ||
              `n8n-Proxy meldet HTTP ${res.status}. Ist der n8n-Workflow auf Active gestellt bzw. läuft 'Listen for test event'?`
          );
        }
        const agentMsg: ChatNachricht = {
          id: `a-${Date.now()}`,
          rolle: "assistent",
          text: String(data.output || "(Keine Textantwort vom n8n-Agenten erhalten)"),
          zeit: uhrzeitKurz(),
          modus: "n8n",
          trace: {
            genutzte_tools: Array.isArray(data.genutzte_tools) ? data.genutzte_tools : [],
            runden: Number(data.runden || 1),
            selbstcheck: String(data.selbstcheck || "aktiv"),
            system_aktionen: Array.isArray(data.system_aktionen) ? data.system_aktionen : [],
            denk_spur: Array.isArray(data.denk_spur) ? data.denk_spur : [],
          },
        };
        setNachrichten((prev) => [...prev, agentMsg]);
        setChatStatus("Antwort vom n8n-Agenten empfangen · Live-Board synchronisiert.");
      } catch (err: any) {
        if (err?.name === "AbortError") {
          setChatStatus("Anfrage an n8n abgebrochen.");
        } else {
          setFehler(err?.message || "Verbindung zum n8n-Chat-Proxy fehlgeschlagen.");
          setChatStatus("");
        }
      } finally {
        setLaeuft(false);
        datenLaden();
      }
      return;
    }

    // Lokaler Basis-Wissenschat (/api/chat) per SSE & parseSseChunk
    setChatStatus("Verbinde mit lokalem FlowDesk-Wissenschat…");
    const assistentId = `a-${Date.now()}`;
    setNachrichten((prev) => [
      ...prev,
      {
        id: assistentId,
        rolle: "assistent",
        text: "",
        zeit: uhrzeitKurz(),
        modus: "lokal",
        quellen: [],
      },
    ]);

    try {
      const res = await fetch("/api/chat", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          nachrichten: bisherigerVerlauf.map((m) => ({ rolle: m.rolle, text: m.text })),
        }),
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
          if (ev.typ === "token" && ev.text) {
            const chunkText = ev.text;
            setNachrichten((prev) =>
              prev.map((m) => (m.id === assistentId ? { ...m, text: m.text + chunkText } : m))
            );
          }
          if (ev.typ === "quellen" && ev.quellen) {
            const gefundeneQuellen = ev.quellen;
            setNachrichten((prev) =>
              prev.map((m) => (m.id === assistentId ? { ...m, quellen: gefundeneQuellen } : m))
            );
          }
          if (ev.typ === "done") setChatStatus("Lokale Wissensantwort abgeschlossen.");
        }
      }
    } catch (err: any) {
      if (err?.name === "AbortError") setChatStatus("Ausgabe abgebrochen.");
      else setFehler("Verbindung zum lokalen FlowDesk-Backend (/api/chat) fehlgeschlagen.");
    } finally {
      setLaeuft(false);
      datenLaden();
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

  const offeneFreigaben = freigaben.filter((f) => f.status === "offen");
  const webhookIstGueltig = /^https?:\/\/.+/i.test(webhookUrl.trim());
  const webhookIstTest = webhookUrl.includes("/webhook-test/");

  const gefilterteAnfragen = anfragen.filter((a) => {
    if (boardFilter === "chat") return a.id.startsWith("ANF-CHAT-") || a.text.includes("[Chat-Protokoll]:");
    if (boardFilter === "kunde") return (a.kunde_id || "").toUpperCase() === aktiveKundeId.toUpperCase();
    return true;
  });

  function renderAnfrageKarte(a: Anfrage) {
    const istChatNeu = a.id.startsWith("ANF-CHAT-");
    const hatProtokoll = a.text.includes("[Chat-Protokoll]:");
    return (
      <article
        key={a.id}
        className={`card ticket-card ${istChatNeu ? "ticket-card-chat" : ""} ${hatProtokoll ? "ticket-card-updated" : ""}`}
      >
        <div className="meta-row">
          <div className="badge-group">
            <span className="badge">{a.id}</span>
            {a.kunde_id && <span className="badge badge-subtle">{a.kunde_id}</span>}
            {istChatNeu && <span className="badge badge-live">NEU AUS CHAT</span>}
            {hatProtokoll && !istChatNeu && <span className="badge badge-note">CHAT-NOTIZ</span>}
          </div>
          <div className="badge-group">
            <span className="status-pill">{a.status}</span>
            <span className={`prio prio-${a.prioritaet}`}>{a.prioritaet}</span>
          </div>
        </div>
        <h3>{a.betreff}</h3>
        <p className="ticket-text">{a.text}</p>
      </article>
    );
  }

  function renderFreigabeKarte(f: Freigabe) {
    const istChatFrg = f.id.startsWith("FRG-CHAT-");
    return (
      <article key={f.id} className={`card ${istChatFrg ? "freigabe-card-chat" : ""}`}>
        <div className="meta-row">
          <div className="badge-group">
            <span className="badge">{f.id}</span>
            <span className="badge badge-subtle">Ticket: {f.anfrage_id}</span>
            {istChatFrg && <span className="badge badge-gov">AGENT-ESKALATION</span>}
          </div>
          <span className={`status-pill status-${f.status}`}>{f.status}</span>
        </div>
        <p className="freigabe-aktion">
          <strong>Aktion:</strong> <code>{f.aktion}</code>
        </p>
        <p className="freigabe-begruendung">
          <strong>Begründung:</strong> {f.begruendung}
        </p>
        <pre className="code">{f.entwurf}</pre>
        {f.status === "offen" && (
          <div className="actions">
            <button onClick={() => entscheiden(f.id, "freigegeben")}>Freigeben (Teamleitung)</button>
            <button className="stop" onClick={() => entscheiden(f.id, "abgelehnt")}>
              Ablehnen
            </button>
          </div>
        )}
      </article>
    );
  }

  function renderSupportChat(vollbild = false) {
    return (
      <section className={`card chat-panel ${vollbild ? "chat-panel-full" : ""}`}>
        <div className="chat-header-row">
          <div>
            <span className="section-kicker">EMBEDDED MULTI-TURN SUPPORT-AGENT</span>
            <h2>Nordwerk Kunden- &amp; Service-Chat</h2>
          </div>
          <div className="mode-switch" role="group" aria-label="Chat-Modus wählen">
            <button
              type="button"
              className={chatModus === "n8n" ? "active" : ""}
              onClick={() => setChatModus("n8n")}
            >
              Live n8n Support-Agent (Webhook)
            </button>
            <button
              type="button"
              className={chatModus === "lokal" ? "active" : ""}
              onClick={() => setChatModus("lokal")}
            >
              Lokaler Basis-Wissenschat (/api/chat)
            </button>
          </div>
        </div>

        <div className="ai-notice">
          Hinweis gemäß EU AI Act (Art. 50): Du chattest mit dem KI-gestützten Nordwerk-Support-Agenten.
          Vertrags-, Lager- und Freigabeaktionen werden live gegen SQLite geprüft.
        </div>

        {chatModus === "n8n" && (
          <div className="webhook-box">
            <div className="webhook-label-row">
              <label htmlFor="n8n-webhook-input">
                <strong>Deine n8n-Webhook-URL</strong>
              </label>
              <span className={`webhook-indicator ${webhookIstGueltig ? "ok" : "missing"}`}>
                <span className="dot" />
                {webhookIstGueltig
                  ? webhookIstTest
                    ? "Verbunden (Test-URL · 'Listen for test event' in n8n starten)"
                    : "Verbunden (Produktions-URL · Workflow auf Active)"
                  : "Webhook-URL aus n8n hier einfügen"}
              </span>
            </div>
            <input
              id="n8n-webhook-input"
              type="url"
              value={webhookUrl}
              onChange={(e) => webhookUrlSpeichern(e.target.value)}
              placeholder="https://.../webhook-test/flowdesk-support-agent-u1 (oder /webhook/...)"
              aria-label="Deine n8n-Webhook-URL"
            />
          </div>
        )}

        <div className="persona-bar">
          <div className="persona-select-wrap">
            <label htmlFor="persona-select">
              <strong>Kunden-Rolle im Chat simulieren</strong>
            </label>
            <select
              id="persona-select"
              value={aktiveKundeId}
              onChange={(e) => personaWechseln(e.target.value)}
            >
              {KUNDEN_PERSONAS.map((p) => (
                <option key={p.kunde_id} value={p.kunde_id}>
                  {p.label}
                </option>
              ))}
            </select>
            <span className={`persona-hint ${aktiveKundeId === "K-103" || aktiveKundeId === "K-999" ? "warn" : ""}`}>
              {aktivePersona.kurzinfo} · Session: <code>{sessionId}</code>
            </span>
          </div>
          <button
            type="button"
            className="btn-secondary"
            onClick={() => neuesGespraechStarten(aktiveKundeId)}
          >
            Neues Gespräch
          </button>
        </div>

        <div className="prompt-chips" aria-label="Beispiel-Prompts zum schnellen Testen">
          {BEISPIEL_PROMPTS.map((bp) => (
            <button
              key={bp.titel}
              type="button"
              className="prompt-chip"
              onClick={() => beispielUebernehmen(bp.kunde_id, bp.prompt)}
              title={bp.prompt}
            >
              {bp.titel}
            </button>
          ))}
        </div>

        <div className="chat-stream" role="log" aria-live="polite">
          {nachrichten.length === 0 && (
            <div className="chat-empty">
              <strong>Bereit für deinen Multi-Turn-Dialog!</strong>
              <p>
                Wähle oben eine Kunden-Rolle oder klicke auf einen der 4 Beispiel-Prompts. Sobald dein Agent
                ein Ticket anlegt, eine Notiz ergänzt oder eine Freigabe anfordert, erscheint die Änderung in
                derselben Sekunde live auf dem Board.
              </p>
            </div>
          )}

          {nachrichten.map((m) => (
            <div
              key={m.id}
              className={`bubble-row ${m.rolle === "kunde" ? "bubble-row-user" : "bubble-row-agent"}`}
            >
              <div className={`bubble ${m.rolle === "kunde" ? "bubble-user" : "bubble-agent"}`}>
                <div className="bubble-meta">
                  <strong>
                    {m.rolle === "kunde"
                      ? m.kundeBadge || "Kunde"
                      : m.modus === "n8n"
                      ? "Nordwerk Support-Agent (n8n)"
                      : "FlowDesk Basis-Wissenschat"}
                  </strong>
                  <span>{m.zeit}</span>
                </div>
                <div className="bubble-text">{m.text || (laeuft ? "…" : "")}</div>

                {m.rolle === "assistent" && m.trace && (
                  <div className="action-trace">
                    <div className="trace-title">Live-Agenten-Spur (Action Trace)</div>
                    <div className="trace-badges">
                      {m.trace.genutzte_tools.length > 0 ? (
                        m.trace.genutzte_tools.map((tool) => (
                          <span key={tool} className={toolBadgeKlasse(tool)}>
                            Tool: {tool}
                          </span>
                        ))
                      ) : (
                        <span className="trace-badge trace-tool-none">0 Tools aufgerufen</span>
                      )}
                      <span className="trace-badge trace-rounds">Runden: {m.trace.runden}</span>
                      <span className={selbstcheckKlasse(m.trace.selbstcheck)}>
                        Selbstcheck: {m.trace.selbstcheck}
                      </span>
                      {m.trace.system_aktionen.map((akt) => (
                        <span key={akt} className="trace-badge trace-sys-action">
                          Live-Aktion: {akt}
                        </span>
                      ))}
                    </div>
                    <details className="trace-details">
                      <summary>
                        Denk- &amp; Werkzeug-Schritte anzeigen ({m.trace.denk_spur.length})
                      </summary>
                      {m.trace.denk_spur.length > 0 ? (
                        <ol className="trace-step-list">
                          {m.trace.denk_spur.map((schritt, idx) => (
                            <li key={idx}>{schritt}</li>
                          ))}
                        </ol>
                      ) : (
                        <p className="trace-empty-note">
                          Keine Zwischenschritte übermittelt (in diesem Lauf wurden keine Werkzeuge gezogen).
                        </p>
                      )}
                    </details>
                  </div>
                )}

                {m.rolle === "assistent" && m.quellen && m.quellen.length > 0 && (
                  <div className="sources">
                    <strong>Belegte Handbuch-Quellen:</strong>
                    <ul>
                      {m.quellen.map((q) => (
                        <li key={q.nr}>
                          [{q.nr}] {q.titel} <code>({q.quelle})</code>
                        </li>
                      ))}
                    </ul>
                  </div>
                )}
              </div>
            </div>
          ))}

          {laeuft && chatModus === "n8n" && (
            <div className="bubble-row bubble-row-agent">
              <div className="bubble bubble-agent bubble-pending">
                <strong>Nordwerk Support-Agent arbeitet…</strong>
                <p>Prüft Kundenakte, Handbücher, Lagerbestand &amp; Freigaberegeln in Echtzeit…</p>
              </div>
            </div>
          )}
          <div ref={chatEndeRef} />
        </div>

        {chatStatus && <p className="status">{chatStatus}</p>}
        {fehler && (
          <p className="error" role="alert">
            {fehler}
          </p>
        )}

        <form onSubmit={chatSenden} className="chat-form">
          <input
            ref={eingabeRef}
            value={frage}
            onChange={(e) => setFrage(e.target.value)}
            placeholder={`Nachricht als ${aktivePersona.kunde_id} (${aktivePersona.kunde_name}) schreiben…`}
            aria-label="Deine Nachricht im Support-Chat"
          />
          <button type="submit" disabled={laeuft || !frage.trim()}>
            {laeuft ? "Läuft…" : "Senden"}
          </button>
          {laeuft && (
            <button type="button" className="stop" onClick={() => abortRef.current?.abort()}>
              Stopp
            </button>
          )}
        </form>
      </section>
    );
  }

  return (
    <div className="shell">
      <header className="topbar">
        <div>
          <span className="kicker">NORDWERK SERVICE GMBH · KI ADVANCED II · SUPPORT-COCKPIT</span>
          <h1>FlowDesk Service-Plattform</h1>
        </div>
        <nav className="tabs" aria-label="Hauptnavigation">
          <button className={tab === "cockpit" ? "active" : ""} onClick={() => setTab("cockpit")}>
            Split-Cockpit (Live-Board + Chat)
          </button>
          <button className={tab === "anfragen" ? "active" : ""} onClick={() => setTab("anfragen")}>
            Anfragen ({anfragen.length})
          </button>
          <button className={tab === "kunden_lager" ? "active" : ""} onClick={() => setTab("kunden_lager")}>
            Kunden &amp; Lager
          </button>
          <button className={tab === "chat" ? "active" : ""} onClick={() => setTab("chat")}>
            Support-Chat (Vollbild)
          </button>
          <button className={tab === "freigaben" ? "active" : ""} onClick={() => setTab("freigaben")}>
            Freigaben ({offeneFreigaben.length} offen)
          </button>
          <button
            type="button"
            className="btn-refresh"
            onClick={datenLaden}
            title={`Letzte Synchronisation: ${letzterSync}`}
          >
            Aktualisieren
          </button>
        </nav>
      </header>

      <main className="content">
        {tab === "cockpit" && (
          <div className="cockpit-split">
            <div className="board-column">
              {offeneFreigaben.length > 0 && (
                <section className="board-section freigaben-alert-box">
                  <div className="section-header">
                    <div>
                      <span className="section-kicker kicker-amber">HUMAN-IN-THE-LOOP SCHLEUSE</span>
                      <h2>Offene Teamleitungs-Freigaben ({offeneFreigaben.length})</h2>
                    </div>
                  </div>
                  <div className="stack-list">{offeneFreigaben.map(renderFreigabeKarte)}</div>
                </section>
              )}

              <section className="board-section">
                <div className="section-header">
                  <div>
                    <span className="section-kicker">LIVE SQLITE TICKET-BOARD · SYNC {letzterSync}</span>
                    <h2>Aktuelle Service-Anfragen ({gefilterteAnfragen.length})</h2>
                  </div>
                  <div className="filter-pills">
                    <button
                      type="button"
                      className={boardFilter === "alle" ? "active" : ""}
                      onClick={() => setBoardFilter("alle")}
                    >
                      Alle ({anfragen.length})
                    </button>
                    <button
                      type="button"
                      className={boardFilter === "kunde" ? "active" : ""}
                      onClick={() => setBoardFilter("kunde")}
                    >
                      {aktiveKundeId}
                    </button>
                    <button
                      type="button"
                      className={boardFilter === "chat" ? "active" : ""}
                      onClick={() => setBoardFilter("chat")}
                    >
                      Aus Chat
                    </button>
                  </div>
                </div>

                {offeneFreigaben.length === 0 && (
                  <div className="hitl-idle-bar">
                    HITL-Schleuse bereit: <strong>0 offene Freigaben</strong> (neue{" "}
                    <code>FRG-CHAT-…</code>-Anträge erscheinen sofort hier).
                  </div>
                )}

                <div className="stack-list">
                  {gefilterteAnfragen.length === 0 ? (
                    <p className="status">Keine Tickets für diesen Filter gefunden.</p>
                  ) : (
                    gefilterteAnfragen.map(renderAnfrageKarte)
                  )}
                </div>
              </section>
            </div>

            <div className="chat-column">{renderSupportChat(false)}</div>
          </div>
        )}

        {tab === "anfragen" && <section className="grid">{anfragen.map(renderAnfrageKarte)}</section>}

        {tab === "kunden_lager" && (
          <div className="stammdaten-layout">
            <section className="card">
              <div className="section-header">
                <div>
                  <span className="section-kicker">LIVE-PRÜFUNG: GET /api/support/kunden</span>
                  <h2>Kunden- &amp; Vertragsakten ({kundenListe.length})</h2>
                </div>
                <div className="inline-search">
                  <input
                    value={kundenSuche}
                    onChange={(e) => {
                      setKundenSuche(e.target.value);
                      stammdatenLaden(e.target.value, ersatzteilSuche);
                    }}
                    placeholder="Kunde, Firma, Vertrag suchen (z. B. LeineMed oder K-999)…"
                    aria-label="Kundenakten durchsuchen"
                  />
                </div>
              </div>
              {kundenTipp && <div className="self-correction-callout">{kundenTipp}</div>}
              <div className="grid">
                {kundenListe.map((k) => (
                  <article key={k.kunde_id} className="card subcard">
                    <div className="meta-row">
                      <span className="badge">{k.kunde_id}</span>
                      <span className="status-pill">{k.standort}</span>
                    </div>
                    <h3>{k.firma}</h3>
                    <p className="subcard-person">
                      {k.ansprechperson} · <code>{k.email}</code>
                    </p>
                    {k.vertraege.map((v) => (
                      <div
                        key={v.vertrag_id}
                        className={`contract-box ${v.status === "abgelaufen" ? "contract-expired" : ""}`}
                      >
                        <div className="meta-row">
                          <strong>
                            {v.nummer} · {v.anlage_typ}
                          </strong>
                          <span className={`status-pill status-${v.status}`}>{v.status}</span>
                        </div>
                        <div className="contract-facts">
                          SLA {v.sla_klasse} ({v.reaktionszeit_stunden}h) · gültig bis {v.gueltig_bis} · Freigabe ab{" "}
                          <strong>{v.freigabe_ab_eur} EUR</strong>
                        </div>
                        <div className="contract-hint">{v.hinweis}</div>
                      </div>
                    ))}
                    <div className="ticket-ref-row">
                      Offene Tickets ({k.offene_tickets_anzahl}):{" "}
                      {k.offene_ticket_ids.length > 0 ? k.offene_ticket_ids.join(", ") : "keine"}
                    </div>
                  </article>
                ))}
              </div>
            </section>

            <section className="card">
              <div className="section-header">
                <div>
                  <span className="section-kicker">LIVE-PRÜFUNG: GET /api/support/ersatzteile</span>
                  <h2>Nordwerk Ersatzteil-Lager &amp; Preisschwellen ({ersatzteileListe.length})</h2>
                </div>
                <div className="inline-search">
                  <input
                    value={ersatzteilSuche}
                    onChange={(e) => {
                      setErsatzteilSuche(e.target.value);
                      stammdatenLaden(kundenSuche, e.target.value);
                    }}
                    placeholder="Artikel-Nr. oder Anlage filtern (z. B. KZ-12, NW-SENS-804)…"
                    aria-label="Ersatzteile durchsuchen"
                  />
                </div>
              </div>
              <div className="table-wrap">
                <table className="data-table">
                  <thead>
                    <tr>
                      <th>Artikel-Nr.</th>
                      <th>Bezeichnung &amp; Kategorie</th>
                      <th>Kompatibel mit</th>
                      <th>Preis</th>
                      <th>Bestand</th>
                      <th>Freigabe-Regel (Basis 250 EUR)</th>
                    </tr>
                  </thead>
                  <tbody>
                    {ersatzteileListe.map((t) => (
                      <tr key={t.artikel_nr}>
                        <td>
                          <code>{t.artikel_nr}</code>
                        </td>
                        <td>
                          <strong>{t.bezeichnung}</strong>
                          <div className="muted-sub">{t.kategorie}</div>
                        </td>
                        <td>{t.kompatibel_mit}</td>
                        <td className="num">{t.preis_eur.toFixed(2)} EUR</td>
                        <td className="num">
                          <span className={`stock-pill ${t.auf_lager ? "in-stock" : "out-stock"}`}>
                            {t.bestand} Stk.
                          </span>
                        </td>
                        <td>
                          {t.freigabe_noetig_ab_250_eur ? (
                            <span className="trace-badge trace-tool-gov">Ab 250 EUR freigabepflichtig</span>
                          ) : (
                            <span className="trace-badge trace-check-ok">Unter 250-EUR-Schwelle</span>
                          )}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </section>
          </div>
        )}

        {tab === "chat" && renderSupportChat(true)}

        {tab === "freigaben" && (
          <section className="grid">
            {freigaben.length === 0 && (
              <p className="status">Aktuell liegen keine offenen oder entschiedenen Freigaben vor.</p>
            )}
            {freigaben.map(renderFreigabeKarte)}
          </section>
        )}
      </main>
    </div>
  );
}
