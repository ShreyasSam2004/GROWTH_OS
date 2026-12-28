"use client";

import { ArrowUp, X } from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";

import { Failed } from "@/components/bits";
import { Button } from "@/components/ui/button";
import { api, newKey, type ApiError } from "@/lib/api";
import { clock } from "@/lib/format";

type Lang = "en" | "ta";
type Session = { token: string; org: string; demo: boolean; greeting: string; lang: Lang };
type Message = { id: string; sender: string; body: string; at: string };
type Transcript = { status: string; messages: Message[] };

const T = {
  en: { you: "You", assistant: "Assistant", team: "Team", write: "Write a message", send: "Send", busy: "Writing a reply…", retry: "Not sent.", human: "A person from the team is in this chat.", close: "Close chat", demo: "Demo chat. Please do not enter real personal details." },
  ta: { you: "நீங்கள்", assistant: "உதவியாளர்", team: "குழு", write: "செய்தி எழுதுங்கள்", send: "அனுப்பு", busy: "பதில் எழுதப்படுகிறது…", retry: "அனுப்பப்படவில்லை.", human: "எங்கள் குழுவினர் ஒருவர் இந்த உரையாடலில் உள்ளார்.", close: "மூடு", demo: "டெமோ உரையாடல். உண்மையான தனிப்பட்ட விவரங்களை உள்ளிட வேண்டாம்." },
};

// Browsers can refuse storage inside another site's frame. The chat still works, it just does not survive a reload.
function store(key: string, value?: Session | null): Session | null {
  try {
    const k = `growthos-chat:${key}`;
    if (value) sessionStorage.setItem(k, JSON.stringify(value));
    else if (value === null) sessionStorage.removeItem(k);
    else return JSON.parse(sessionStorage.getItem(k) ?? "null");
  } catch {
    // no storage
  }
  return null;
}

export function Chat({ widgetKey, campaign, prefer }: { widgetKey: string; campaign: string; prefer: Lang }) {
  const [session, setSession] = useState<Session | null>(null);
  const [ready, setReady] = useState(false);
  const [error, setError] = useState<ApiError | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    // Storage exists only in the browser, so it is read after the first paint.
    const id = requestAnimationFrame(() => {
      setSession(store(widgetKey));
      setReady(true);
    });
    return () => cancelAnimationFrame(id);
  }, [widgetKey]);

  const start = async (lang: Lang) => {
    setBusy(true);
    setError(null);
    try {
      const s = { ...(await api<Omit<Session, "lang">>("/public/chat", { body: { key: widgetKey, language: lang, campaign_id: campaign } })), lang };
      store(widgetKey, s);
      setSession(s);
    } catch (e) {
      setError(e as ApiError);
    } finally {
      setBusy(false);
    }
  };

  const t = T[session?.lang ?? prefer];
  const langs: [Lang, string][] = [["en", "English"], ["ta", "தமிழ்"]];
  return (
    <div lang={session?.lang ?? "en"} className="mx-auto flex h-dvh max-w-xl flex-col bg-card text-sm">
      <header className="flex items-center justify-between gap-3 bg-primary px-4 py-3 text-primary-foreground">
        <h1 className="truncate text-base font-semibold">{session?.org ?? "Chat"}</h1>
        <CloseButton label={t.close} />
      </header>
      {session ? (
        <Talk key={session.token} session={session} expired={() => (store(widgetKey, null), setSession(null))} />
      ) : (
        ready && (
          <div className="flex flex-1 flex-col justify-center gap-5 p-6">
            <p className="font-heading text-xl leading-snug font-semibold">
              Which language do you prefer?
              <span lang="ta" className="mt-1 block text-lg">
                எந்த மொழியில் பேசலாம்?
              </span>
            </p>
            <div className="grid grid-cols-2 gap-2">
              {(prefer === "ta" ? langs.reverse() : langs).map(([k, label]) => (
                <Button key={k} size="lg" variant={k === prefer ? "default" : "outline"} disabled={busy} onClick={() => void start(k)} lang={k}>
                  {label}
                </Button>
              ))}
            </div>
            {error && <Failed error={error} />}
          </div>
        )
      )}
    </div>
  );
}

/** Shown only inside another page's frame. */
function CloseButton({ label }: { label: string }) {
  const [framed, setFramed] = useState(false);
  useEffect(() => {
    const id = requestAnimationFrame(() => setFramed(window.parent !== window));
    return () => cancelAnimationFrame(id);
  }, []);
  if (!framed) return null;
  return (
    <button type="button" aria-label={label} className="rounded-md p-1 outline-none hover:bg-white/15 focus-visible:ring-2 focus-visible:ring-white" onClick={() => window.parent.postMessage("growthos:close", "*")}>
      <X className="size-5" />
    </button>
  );
}

function Talk({ session, expired }: { session: Session; expired: () => void }) {
  const t = T[session.lang];
  const [data, setData] = useState<Transcript>({ status: "ai", messages: [] });
  const [sending, setSending] = useState<{ id: string; text: string; failed?: ApiError } | null>(null);
  const [text, setText] = useState("");
  const end = useRef<HTMLDivElement>(null);
  const lost = useRef(expired);

  const headers = useCallback(() => ({ "X-Chat-Token": session.token }), [session.token]);

  useEffect(() => {
    let stop = false;
    const poll = async () => {
      if (document.hidden) return;
      try {
        const d = await api<Transcript>("/public/chat/messages", { headers: headers() });
        if (!stop) setData(d);
      } catch (e) {
        if ([401, 403, 404].includes((e as ApiError).status)) lost.current();
      }
    };
    void poll();
    const id = setInterval(() => void poll(), 5000);
    return () => {
      stop = true;
      clearInterval(id);
    };
  }, [headers]);

  useEffect(() => {
    const box = end.current?.parentElement;
    if (box) box.scrollTop = box.scrollHeight;
  }, [data.messages.length, data.status, sending]);

  const send = async (m: { id: string; text: string }) => {
    setSending(m);
    try {
      setData(await api<Transcript>("/public/chat/message", { body: m, headers: headers() }));
      setSending(null);
    } catch (e) {
      setSending({ ...m, failed: e as ApiError });
    }
  };
  const submit = () => {
    const v = text.trim();
    if (!v || (sending && !sending.failed)) return;
    setText("");
    void send({ id: newKey(), text: v });
  };
  // The poll can show a message before its own request has returned.
  const pending = sending && !data.messages.some((m) => m.sender === "customer" && m.body === sending.text && data.messages.indexOf(m) === data.messages.length - 1) ? sending : null;

  return (
    <>
      <div className="flex-1 overflow-y-auto px-4 py-4" role="log" aria-live="polite">
        {session.demo && <p className="mb-3 text-center text-xs text-muted-foreground">{t.demo}</p>}
        <ul className="space-y-3">
          <Bubble who={t.assistant} body={session.greeting} />
          {data.messages.map((m) => (
            <Bubble key={m.id} mine={m.sender === "customer"} who={m.sender === "customer" ? t.you : m.sender === "human" ? t.team : t.assistant} at={m.at} body={m.body} />
          ))}
          {pending && <Bubble mine who={t.you} body={pending.text} faded />}
        </ul>
        {sending && !sending.failed && <p className="mt-3 text-xs text-muted-foreground">{t.busy}</p>}
        {sending?.failed && (
          <div className="mt-3">
            <Failed error={{ message: `${t.retry} ${sending.failed.message}` }} retry={() => void send({ id: sending.id, text: sending.text })} />
          </div>
        )}
        <div ref={end} />
      </div>
      {data.status === "human" && <p className="border-t bg-accent px-4 py-2 text-xs">{t.human}</p>}
      <form
        className="flex items-end gap-2 border-t p-3"
        onSubmit={(e) => {
          e.preventDefault();
          submit();
        }}
      >
        <textarea
          aria-label={t.write}
          placeholder={t.write}
          rows={1}
          maxLength={2000}
          value={text}
          onChange={(e) => setText(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
              e.preventDefault();
              submit();
            }
          }}
          className="field-sizing-content max-h-32 min-h-10 flex-1 resize-none rounded-lg border border-input bg-card px-3 py-2 text-base outline-none focus-visible:border-ring focus-visible:ring-3 focus-visible:ring-ring/40 sm:text-sm"
        />
        <Button type="submit" size="icon-lg" aria-label={t.send} disabled={!text.trim() || !!(sending && !sending.failed)}>
          <ArrowUp />
        </Button>
      </form>
    </>
  );
}

function Bubble({ mine, who, body, at, faded }: { mine?: boolean; who: string; body: string; at?: string; faded?: boolean }) {
  return (
    <li className={mine ? "flex flex-col items-end" : "flex flex-col items-start"}>
      <p className={`max-w-[85%] rounded-xl px-3.5 py-2.5 leading-relaxed break-words whitespace-pre-line ${mine ? "bg-primary text-primary-foreground" : "bg-secondary"} ${faded ? "opacity-60" : ""}`}>{body}</p>
      <span className="mt-1 text-[0.7rem] text-muted-foreground">
        {who}
        {at && `, ${clock(at)}`}
      </span>
    </li>
  );
}
