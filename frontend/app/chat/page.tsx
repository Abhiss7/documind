"use client";

import { FormEvent, useCallback, useEffect, useRef, useState } from "react";
import { useRouter } from "next/navigation";
import {
  api,
  ApiError,
  Citation,
  Conversation,
  DocumentItem,
  getToken,
  Message,
  setToken,
  streamAnswer,
} from "@/lib/api";
import { AnswerText } from "@/components/AnswerText";

type UiMessage = Omit<Message, "id" | "created_at"> & { id: number | string; pending?: boolean };

export default function ChatPage() {
  const router = useRouter();
  const [documents, setDocuments] = useState<DocumentItem[]>([]);
  const [selectedDocs, setSelectedDocs] = useState<number[]>([]);
  const [conversations, setConversations] = useState<Conversation[]>([]);
  const [activeId, setActiveId] = useState<number | null>(null);
  const [messages, setMessages] = useState<UiMessage[]>([]);
  const [input, setInput] = useState("");
  const [streaming, setStreaming] = useState(false);
  const [source, setSource] = useState<Citation | null>(null);
  const [error, setError] = useState<string | null>(null);
  const fileInput = useRef<HTMLInputElement>(null);
  const bottom = useRef<HTMLDivElement>(null);

  const handleError = useCallback(
    (err: unknown) => {
      if (err instanceof ApiError && err.status === 401) router.replace("/login");
      else setError(err instanceof Error ? err.message : "Something went wrong");
    },
    [router],
  );

  const loadDocuments = useCallback(
    () => api.listDocuments().then(setDocuments).catch(handleError),
    [handleError],
  );

  useEffect(() => {
    if (!getToken()) {
      router.replace("/login");
      return;
    }
    loadDocuments();
    api.listConversations().then(setConversations).catch(handleError);
  }, [router, loadDocuments, handleError]);

  // Poll while any document is still being processed
  useEffect(() => {
    if (!documents.some((d) => d.status === "processing")) return;
    const t = setInterval(loadDocuments, 2000);
    return () => clearInterval(t);
  }, [documents, loadDocuments]);

  useEffect(() => {
    bottom.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages]);

  async function openConversation(id: number) {
    setActiveId(id);
    setSource(null);
    try {
      setMessages(await api.listMessages(id));
    } catch (err) {
      handleError(err);
    }
  }

  async function upload(files: FileList | null) {
    if (!files) return;
    setError(null);
    for (const file of Array.from(files)) {
      try {
        await api.uploadDocument(file);
      } catch (err) {
        handleError(err);
      }
    }
    if (fileInput.current) fileInput.current.value = "";
    loadDocuments();
  }

  async function removeDocument(id: number) {
    await api.deleteDocument(id).catch(handleError);
    setSelectedDocs((s) => s.filter((d) => d !== id));
    loadDocuments();
  }

  async function removeConversation(id: number) {
    await api.deleteConversation(id).catch(handleError);
    setConversations((c) => c.filter((x) => x.id !== id));
    if (activeId === id) {
      setActiveId(null);
      setMessages([]);
    }
  }

  async function send(e: FormEvent) {
    e.preventDefault();
    const question = input.trim();
    if (!question || streaming) return;
    setInput("");
    setError(null);
    setStreaming(true);

    try {
      let convId = activeId;
      if (convId === null) {
        const conv = await api.createConversation();
        convId = conv.id;
        setActiveId(conv.id);
      }

      const pendingId = `pending-${Date.now()}`;
      setMessages((m) => [
        ...m,
        { id: `user-${Date.now()}`, role: "user", content: question, citations: null },
        { id: pendingId, role: "assistant", content: "", citations: null, pending: true },
      ]);
      const update = (fn: (m: UiMessage) => UiMessage) =>
        setMessages((all) => all.map((m) => (m.id === pendingId ? fn(m) : m)));

      await streamAnswer(convId, question, selectedDocs.length ? selectedDocs : null, {
        onSources: (citations) => update((m) => ({ ...m, citations })),
        onToken: (token) => update((m) => ({ ...m, content: m.content + token })),
        onDone: (id) => update((m) => ({ ...m, id, pending: false })),
        onError: (msg) => {
          setError(msg);
          update((m) => ({ ...m, pending: false }));
        },
      });
      api.listConversations().then(setConversations).catch(handleError);
    } catch (err) {
      handleError(err);
    } finally {
      setStreaming(false);
    }
  }

  const readyCount = documents.filter((d) => d.status === "ready").length;

  return (
    <div className="flex h-screen">
      {/* Sidebar */}
      <aside className="flex w-72 shrink-0 flex-col border-r border-stone-200 bg-white">
        <div className="flex items-center justify-between px-4 py-3">
          <span className="font-semibold">DocuMind</span>
          <button
            onClick={() => {
              setToken(null);
              router.replace("/login");
            }}
            className="text-xs text-stone-500 hover:text-stone-900"
          >
            Sign out
          </button>
        </div>

        <section className="border-t border-stone-100 px-4 py-3">
          <div className="mb-2 flex items-center justify-between">
            <h2 className="text-xs font-medium uppercase tracking-wide text-stone-500">Documents</h2>
            <button
              onClick={() => fileInput.current?.click()}
              className="rounded border border-stone-300 px-2 py-0.5 text-xs hover:bg-stone-50"
            >
              Upload
            </button>
            <input
              ref={fileInput}
              type="file"
              accept=".pdf,.txt,.md"
              multiple
              hidden
              onChange={(e) => upload(e.target.files)}
            />
          </div>
          {documents.length === 0 && (
            <p className="text-xs text-stone-400">Upload a PDF, TXT or MD file to start.</p>
          )}
          <ul className="max-h-64 space-y-1 overflow-y-auto">
            {documents.map((d) => (
              <li key={d.id} className="group flex items-center gap-2 text-sm">
                <input
                  type="checkbox"
                  disabled={d.status !== "ready"}
                  checked={selectedDocs.includes(d.id)}
                  onChange={(e) =>
                    setSelectedDocs((s) =>
                      e.target.checked ? [...s, d.id] : s.filter((x) => x !== d.id),
                    )
                  }
                />
                <span className="flex-1 truncate" title={d.error ?? d.filename}>
                  {d.filename}
                </span>
                <span
                  className={
                    d.status === "ready"
                      ? "text-xs text-emerald-600"
                      : d.status === "failed"
                        ? "text-xs text-red-600"
                        : "text-xs text-amber-600"
                  }
                >
                  {d.status === "ready" ? `${d.page_count}p` : d.status}
                </span>
                <button
                  onClick={() => removeDocument(d.id)}
                  className="hidden text-xs text-stone-400 hover:text-red-600 group-hover:block"
                  aria-label={`Delete ${d.filename}`}
                >
                  ✕
                </button>
              </li>
            ))}
          </ul>
          {readyCount > 0 && (
            <p className="mt-2 text-xs text-stone-400">
              {selectedDocs.length ? `Searching ${selectedDocs.length} selected` : "Searching all documents"}
            </p>
          )}
        </section>

        <section className="flex min-h-0 flex-1 flex-col border-t border-stone-100 px-4 py-3">
          <div className="mb-2 flex items-center justify-between">
            <h2 className="text-xs font-medium uppercase tracking-wide text-stone-500">Chats</h2>
            <button
              onClick={() => {
                setActiveId(null);
                setMessages([]);
                setSource(null);
              }}
              className="rounded border border-stone-300 px-2 py-0.5 text-xs hover:bg-stone-50"
            >
              New
            </button>
          </div>
          <ul className="space-y-0.5 overflow-y-auto">
            {conversations.map((c) => (
              <li key={c.id} className="group flex items-center">
                <button
                  onClick={() => openConversation(c.id)}
                  className={`flex-1 truncate rounded px-2 py-1 text-left text-sm ${
                    c.id === activeId ? "bg-stone-100 font-medium" : "hover:bg-stone-50"
                  }`}
                >
                  {c.title}
                </button>
                <button
                  onClick={() => removeConversation(c.id)}
                  className="hidden px-1 text-xs text-stone-400 hover:text-red-600 group-hover:block"
                  aria-label="Delete chat"
                >
                  ✕
                </button>
              </li>
            ))}
          </ul>
        </section>
      </aside>

      {/* Chat */}
      <main className="flex min-w-0 flex-1 flex-col">
        <div className="flex-1 overflow-y-auto px-6 py-6">
          <div className="mx-auto max-w-2xl space-y-6">
            {messages.length === 0 && (
              <div className="pt-24 text-center text-stone-500">
                <p className="text-lg font-medium text-stone-700">Ask anything about your documents</p>
                <p className="mt-1 text-sm">Answers cite the exact file and page they come from.</p>
              </div>
            )}
            {messages.map((m) =>
              m.role === "user" ? (
                <div key={m.id} className="flex justify-end">
                  <div className="max-w-[80%] rounded-2xl bg-stone-900 px-4 py-2 text-white">
                    {m.content}
                  </div>
                </div>
              ) : (
                <div key={m.id} className="rounded-xl border border-stone-200 bg-white px-4 py-3">
                  {m.content ? (
                    <AnswerText text={m.content} citations={m.citations} onCite={setSource} />
                  ) : (
                    <span className="text-sm text-stone-400">Searching documents…</span>
                  )}
                  {m.citations && m.citations.length > 0 && !m.pending && (
                    <div className="mt-3 flex flex-wrap gap-1.5 border-t border-stone-100 pt-2">
                      {m.citations.map((c) => (
                        <button
                          key={c.ref}
                          onClick={() => setSource(c)}
                          className="rounded-full border border-stone-200 px-2 py-0.5 text-xs text-stone-600 hover:bg-stone-50"
                        >
                          [{c.ref}] {c.filename} · p.{c.page}
                        </button>
                      ))}
                    </div>
                  )}
                </div>
              ),
            )}
            <div ref={bottom} />
          </div>
        </div>

        {error && <p className="px-6 pb-2 text-center text-sm text-red-600">{error}</p>}

        <form onSubmit={send} className="border-t border-stone-200 bg-white px-6 py-4">
          <div className="mx-auto flex max-w-2xl gap-2">
            <input
              value={input}
              onChange={(e) => setInput(e.target.value)}
              placeholder={readyCount ? "Ask a question…" : "Upload a document first"}
              disabled={!readyCount || streaming}
              className="flex-1 rounded-lg border border-stone-300 px-4 py-2 outline-none focus:border-stone-500 disabled:bg-stone-50"
            />
            <button
              disabled={!readyCount || streaming || !input.trim()}
              className="rounded-lg bg-stone-900 px-4 text-sm font-medium text-white disabled:opacity-40"
            >
              {streaming ? "…" : "Ask"}
            </button>
          </div>
        </form>
      </main>

      {/* Source panel */}
      {source && (
        <aside className="w-80 shrink-0 overflow-y-auto border-l border-stone-200 bg-white p-4">
          <div className="mb-3 flex items-start justify-between">
            <div>
              <p className="text-sm font-medium">[{source.ref}] {source.filename}</p>
              <p className="text-xs text-stone-500">Page {source.page}</p>
            </div>
            <button onClick={() => setSource(null)} className="text-stone-400 hover:text-stone-900">
              ✕
            </button>
          </div>
          <p className="whitespace-pre-wrap text-sm leading-relaxed text-stone-700">{source.snippet}…</p>
        </aside>
      )}
    </div>
  );
}
