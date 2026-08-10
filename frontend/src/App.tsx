import { useRef, useState, useEffect, type FormEvent } from "react";
import { motion, useScroll, useTransform, AnimatePresence } from "framer-motion";
import Waveform from "./components/Waveform";
import {
  createMeeting,
  pollMeeting,
  getSummary,
  getActionItems,
  getKeyDecisions,
  getOpenQuestions,
  askQuestion,
  type Meeting,
} from "./api";

const PIPELINE = [
  {
    n: "01",
    title: "Listen",
    body: "Drop in a YouTube link or upload a recording. Debrief pulls the audio and gets it ready.",
  },
  {
    n: "02",
    title: "Transcribe",
    body: "Speech becomes text locally — English or Hinglish, translated and cleaned as it goes.",
  },
  {
    n: "03",
    title: "Understand",
    body: "A summary, the action items, the decisions that got made, and what's still open.",
  },
  {
    n: "04",
    title: "Ask",
    body: "Chat with the recording after the fact. Every answer is grounded in what was actually said.",
  },
];

type ResultTab = "summary" | "actions" | "decisions" | "questions" | "ask";

const TABS: { id: ResultTab; label: string }[] = [
  { id: "summary", label: "Summary" },
  { id: "actions", label: "Action Items" },
  { id: "decisions", label: "Decisions" },
  { id: "questions", label: "Open Questions" },
  { id: "ask", label: "Ask" },
];

const EASE = [0.22, 1, 0.36, 1] as const;

function fadeUp(delay = 0) {
  return {
    initial: { opacity: 0, y: 24 },
    whileInView: { opacity: 1, y: 0 },
    viewport: { once: true, margin: "-80px" },
    transition: { duration: 0.6, delay, ease: EASE },
  };
}

export default function App() {
  const heroScrollRef = useRef<HTMLDivElement>(null);
  const toolRef = useRef<HTMLDivElement>(null);

  const { scrollYProgress: navProgress } = useScroll();
  const navBg = useTransform(navProgress, [0, 0.05], ["rgba(21,19,15,0)", "rgba(21,19,15,0.85)"]);

  const [source, setSource] = useState("");
  const [language, setLanguage] = useState<"english" | "hinglish">("english");
  const [meeting, setMeeting] = useState<Meeting | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const [formError, setFormError] = useState<string | null>(null);
  const [activeTab, setActiveTab] = useState<ResultTab>("summary");

  const [results, setResults] = useState<Record<string, string>>({});
  const [loadingTab, setLoadingTab] = useState<ResultTab | null>(null);

  const [chatLog, setChatLog] = useState<{ q: string; a: string }[]>([]);
  const [question, setQuestion] = useState("");
  const [asking, setAsking] = useState(false);

  useEffect(() => {
    if (!meeting || meeting.status === "ready" || meeting.status === "failed") return;
    const stop = pollMeeting(meeting.id, (updated) => setMeeting(updated));
    return stop;
  }, [meeting?.id]);

  const scrollToTool = () => toolRef.current?.scrollIntoView({ behavior: "smooth", block: "start" });

  async function handleSubmit(e: FormEvent) {
    e.preventDefault();
    setFormError(null);
    if (!source.trim()) {
      setFormError("Paste a YouTube link or a local file path first.");
      return;
    }
    setSubmitting(true);
    setResults({});
    setChatLog([]);
    try {
      const { meeting_id } = await createMeeting(source.trim(), language);
      setMeeting({
        id: meeting_id,
        status: "transcribing",
        title: null,
        source,
        language,
        error: null,
        transcript_preview: "",
      });
    } catch (err: any) {
      setFormError(err.message || "Something went wrong starting the job.");
    } finally {
      setSubmitting(false);
    }
  }

  async function loadTab(tab: ResultTab) {
    setActiveTab(tab);
    if (!meeting || meeting.status !== "ready" || results[tab] || tab === "ask") return;
    setLoadingTab(tab);
    try {
      let value = "";
      if (tab === "summary") value = (await getSummary(meeting.id)).summary;
      if (tab === "actions") value = (await getActionItems(meeting.id)).action_items;
      if (tab === "decisions") value = (await getKeyDecisions(meeting.id)).key_decisions;
      if (tab === "questions") value = (await getOpenQuestions(meeting.id)).open_questions;
      setResults((r) => ({ ...r, [tab]: value }));
    } catch (err: any) {
      setResults((r) => ({ ...r, [tab]: `Could not load this: ${err.message}` }));
    } finally {
      setLoadingTab(null);
    }
  }

  async function handleAsk(e: FormEvent) {
    e.preventDefault();
    if (!meeting || !question.trim() || asking) return;
    const q = question.trim();
    setQuestion("");
    setAsking(true);
    try {
      const { answer } = await askQuestion(meeting.id, q);
      setChatLog((log) => [...log, { q, a: answer }]);
    } catch (err: any) {
      setChatLog((log) => [...log, { q, a: `Couldn't get an answer: ${err.message}` }]);
    } finally {
      setAsking(false);
    }
  }

  return (
    <div className="bg-ink text-paper font-body min-h-screen">
      {/* NAV */}
      <motion.nav
        style={{ backgroundColor: navBg }}
        className="fixed top-0 inset-x-0 z-50 backdrop-blur-sm border-b border-line/0"
      >
        <div className="max-w-6xl mx-auto px-6 py-4 flex items-center justify-between">
          <span className="font-display text-xl tracking-tight">Debrief</span>
          <button
            onClick={scrollToTool}
            className="font-mono text-xs tracking-wide px-4 py-2 border border-line rounded-full hover:border-amber hover:text-amber transition-colors"
          >
            Try it →
          </button>
        </div>
      </motion.nav>

      {/* HERO */}
      <section ref={heroScrollRef} className="relative min-h-[160vh]">
        <div className="sticky top-0 h-screen flex flex-col items-center justify-center px-6 text-center overflow-hidden">
          <motion.p
            initial={{ opacity: 0, y: 10 }}
            animate={{ opacity: 1, y: 0 }}
            transition={{ duration: 0.6 }}
            className="font-mono text-xs md:text-sm tracking-[0.2em] text-amber uppercase mb-6"
          >
            Free · Local · Yours
          </motion.p>
          <motion.h1
            initial={{ opacity: 0, y: 16 }}
            animate={{ opacity: 1, y: 0 }}
            transition={{ duration: 0.7, delay: 0.1 }}
            className="font-display text-5xl md:text-7xl leading-[1.05] max-w-3xl"
          >
            Every recording,
            <br />
            <span className="italic text-amber">turned into text</span>
            <br />
            you can act on.
          </motion.h1>
          <motion.p
            initial={{ opacity: 0, y: 16 }}
            animate={{ opacity: 1, y: 0 }}
            transition={{ duration: 0.7, delay: 0.2 }}
            className="mt-6 text-paper/70 max-w-lg text-lg"
          >
            Paste a meeting recording or a YouTube link. Get a transcript, a
            summary, the action items, and a chat you can question afterward.
          </motion.p>

          <motion.div
            initial={{ opacity: 0, y: 16 }}
            animate={{ opacity: 1, y: 0 }}
            transition={{ duration: 0.7, delay: 0.3 }}
            className="mt-10 w-full max-w-xl"
          >
            <Waveform containerRef={heroScrollRef} />
          </motion.div>

          <motion.button
            onClick={scrollToTool}
            initial={{ opacity: 0 }}
            animate={{ opacity: 1 }}
            transition={{ duration: 0.6, delay: 0.6 }}
            className="mt-8 font-mono text-xs tracking-wide text-paper/50 hover:text-amber transition-colors"
          >
            scroll to keep reading ↓
          </motion.button>
        </div>
      </section>

      {/* PIPELINE — a real sequence, so numbering is earned here */}
      <section className="max-w-5xl mx-auto px-6 py-32">
        <motion.h2 {...fadeUp()} className="font-display text-3xl md:text-4xl mb-16 max-w-md">
          What happens when you hit submit.
        </motion.h2>
        <div className="grid md:grid-cols-2 gap-x-12 gap-y-14">
          {PIPELINE.map((step, i) => (
            <motion.div key={step.n} {...fadeUp(i * 0.08)} className="flex gap-5">
              <span className="font-mono text-sm text-brick pt-1">{step.n}</span>
              <div>
                <h3 className="font-display text-2xl mb-2">{step.title}</h3>
                <p className="text-paper/65 leading-relaxed">{step.body}</p>
              </div>
            </motion.div>
          ))}
        </div>
      </section>

      <div className="max-w-5xl mx-auto px-6">
        <motion.div {...fadeUp()} className="h-px bg-line" />
      </div>

      {/* TOOL — the actual functional product */}
      <section ref={toolRef} className="max-w-3xl mx-auto px-6 py-32">
        <motion.h2 {...fadeUp()} className="font-display text-3xl md:text-4xl mb-3">
          Try it on something real.
        </motion.h2>
        <motion.p {...fadeUp(0.05)} className="text-paper/60 mb-10">
          A YouTube link works best for testing. Longer recordings take longer to process.
        </motion.p>

        {/* INPUT FORM */}
        {!meeting && (
          <motion.form {...fadeUp(0.1)} onSubmit={handleSubmit} className="space-y-5">
            <div>
              <label className="font-mono text-xs tracking-wide text-paper/50 uppercase mb-2 block">
                YouTube URL or local file path
              </label>
              <input
                type="text"
                value={source}
                onChange={(e) => setSource(e.target.value)}
                placeholder="https://youtube.com/watch?v=..."
                className="w-full bg-inkraised border border-line rounded-lg px-4 py-3 font-mono text-sm placeholder:text-paper/30 focus:border-amber outline-none transition-colors"
              />
            </div>

            <div>
              <label className="font-mono text-xs tracking-wide text-paper/50 uppercase mb-2 block">
                Language
              </label>
              <div className="flex gap-2">
                {(["english", "hinglish"] as const).map((lang) => (
                  <button
                    type="button"
                    key={lang}
                    onClick={() => setLanguage(lang)}
                    className={`px-4 py-2 rounded-full font-mono text-xs capitalize border transition-colors ${
                      language === lang
                        ? "border-amber text-amber bg-amber/10"
                        : "border-line text-paper/60 hover:border-paper/40"
                    }`}
                  >
                    {lang}
                  </button>
                ))}
              </div>
            </div>

            {formError && <p className="text-brick text-sm font-mono">{formError}</p>}

            <button
              type="submit"
              disabled={submitting}
              className="w-full bg-amber text-ink font-medium py-3 rounded-lg hover:bg-amber/90 disabled:opacity-50 transition-colors"
            >
              {submitting ? "Starting…" : "Debrief this"}
            </button>
          </motion.form>
        )}

        {/* PROCESSING STATE */}
        {meeting && meeting.status !== "ready" && meeting.status !== "failed" && (
          <motion.div initial={{ opacity: 0 }} animate={{ opacity: 1 }} className="text-center py-16">
            <div className="flex justify-center gap-1.5 mb-6">
              {[0, 1, 2].map((i) => (
                <motion.span
                  key={i}
                  className="w-2.5 h-2.5 rounded-full bg-amber"
                  animate={{ opacity: [0.3, 1, 0.3] }}
                  transition={{ duration: 1.2, repeat: Infinity, delay: i * 0.2 }}
                />
              ))}
            </div>
            <p className="font-mono text-sm text-paper/60">
              {meeting.status === "transcribing" ? "Listening and transcribing…" : "Getting started…"}
            </p>
            <p className="text-paper/30 text-xs mt-2 font-mono">This can take a few minutes for longer recordings.</p>
          </motion.div>
        )}

        {/* FAILED STATE */}
        {meeting?.status === "failed" && (
          <motion.div initial={{ opacity: 0 }} animate={{ opacity: 1 }} className="text-center py-16">
            <p className="text-brick font-mono text-sm mb-4">{meeting.error || "Something went wrong."}</p>
            <button
              onClick={() => setMeeting(null)}
              className="font-mono text-xs px-4 py-2 border border-line rounded-full hover:border-amber hover:text-amber transition-colors"
            >
              Try another one
            </button>
          </motion.div>
        )}

        {/* RESULTS */}
        {meeting?.status === "ready" && (
          <motion.div initial={{ opacity: 0, y: 12 }} animate={{ opacity: 1, y: 0 }}>
            {meeting.title && <h3 className="font-display text-2xl mb-6">{meeting.title}</h3>}

            <div className="flex gap-1 mb-6 border-b border-line overflow-x-auto">
              {TABS.map((tab) => (
                <button
                  key={tab.id}
                  onClick={() => loadTab(tab.id)}
                  className={`font-mono text-xs px-4 py-3 whitespace-nowrap border-b-2 transition-colors ${
                    activeTab === tab.id
                      ? "border-amber text-amber"
                      : "border-transparent text-paper/50 hover:text-paper/80"
                  }`}
                >
                  {tab.label}
                </button>
              ))}
            </div>

            <AnimatePresence mode="wait">
              <motion.div
                key={activeTab}
                initial={{ opacity: 0, y: 8 }}
                animate={{ opacity: 1, y: 0 }}
                exit={{ opacity: 0 }}
                transition={{ duration: 0.25 }}
              >
                {activeTab !== "ask" ? (
                  loadingTab === activeTab ? (
                    <p className="font-mono text-sm text-paper/40">Generating…</p>
                  ) : (
                    <div className="whitespace-pre-wrap text-paper/85 leading-relaxed text-sm">
                      {results[activeTab] || "Loading…"}
                    </div>
                  )
                ) : (
                  <div>
                    <div className="space-y-5 mb-6 max-h-96 overflow-y-auto pr-2">
                      {chatLog.length === 0 && (
                        <p className="font-mono text-sm text-paper/40">
                          Ask anything about this recording — grounded in what was actually said.
                        </p>
                      )}
                      {chatLog.map((entry, i) => (
                        <div key={i} className="space-y-2">
                          <p className="font-mono text-xs text-amber">You: {entry.q}</p>
                          <p className="text-paper/85 text-sm whitespace-pre-wrap leading-relaxed">{entry.a}</p>
                        </div>
                      ))}
                      {asking && <p className="font-mono text-xs text-paper/40">Thinking…</p>}
                    </div>
                    <form onSubmit={handleAsk} className="flex gap-2">
                      <input
                        type="text"
                        value={question}
                        onChange={(e) => setQuestion(e.target.value)}
                        placeholder="What did they decide about the deadline?"
                        className="flex-1 bg-inkraised border border-line rounded-lg px-4 py-2.5 text-sm placeholder:text-paper/30 focus:border-amber outline-none transition-colors"
                      />
                      <button
                        type="submit"
                        disabled={asking}
                        className="bg-amber text-ink font-medium px-5 rounded-lg hover:bg-amber/90 disabled:opacity-50 transition-colors text-sm"
                      >
                        Ask
                      </button>
                    </form>
                  </div>
                )}
              </motion.div>
            </AnimatePresence>

            <button
              onClick={() => {
                setMeeting(null);
                setResults({});
                setChatLog([]);
                setSource("");
              }}
              className="mt-10 font-mono text-xs text-paper/40 hover:text-amber transition-colors"
            >
              ← Debrief another recording
            </button>
          </motion.div>
        )}
      </section>

      {/* FOOTER */}
      <footer className="border-t border-line">
        <div className="max-w-6xl mx-auto px-6 py-10 flex items-center justify-between">
          <span className="font-display text-lg">Debrief</span>
          <span className="font-mono text-xs text-paper/30">Runs locally. Nothing leaves your machine but the LLM calls.</span>
        </div>
      </footer>
    </div>
  );
}