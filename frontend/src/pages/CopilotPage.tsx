import React, { useEffect, useState } from 'react';
import { Send } from 'lucide-react';
import { StatusBadge } from '../components/StatusBadge';
import { apiFetch } from '../services/api';

interface ChatMsg {
  role: string;
  content: string;
  provider_used?: string | null;
  model_used?: string | null;
  memory_status?: string;
}

export function CopilotPage() {
  const [conversations, setConversations] = useState<Array<{ id: string; title: string }>>([]);
  const [conversationId, setConversationId] = useState<string | null>(null);
  const [messages, setMessages] = useState<ChatMsg[]>([]);
  const [input, setInput] = useState('');
  const [sending, setSending] = useState(false);
  const [memoryStatus, setMemoryStatus] = useState<string>('unknown');

  useEffect(() => {
    apiFetch<Array<{ id: string; title: string }>>('/api/copilot/conversations').then(setConversations);
    apiFetch<{ status: string }>('/api/memory/status').then((m) => setMemoryStatus(m.status));
  }, []);

  async function selectConversation(id: string) {
    const data = await apiFetch<{ messages: ChatMsg[] }>(`/api/copilot/conversations/${id}`);
    setConversationId(id);
    setMessages(data.messages);
  }

  async function sendMessage(e: React.FormEvent) {
    e.preventDefault();
    if (!input.trim()) return;
    const text = input;
    setInput('');
    setMessages((prev) => [...prev, { role: 'user', content: text }]);
    setSending(true);
    try {
      const res = await apiFetch<{
        conversation_id: string;
        reply: string;
        provider_used: string | null;
        model_used: string | null;
        memory_status: string;
      }>('/api/copilot/chat', {
        method: 'POST',
        body: JSON.stringify({ message: text, conversation_id: conversationId }),
      });
      setConversationId(res.conversation_id);
      setMemoryStatus(res.memory_status);
      setMessages((prev) => [
        ...prev,
        {
          role: 'assistant',
          content: res.reply,
          provider_used: res.provider_used,
          model_used: res.model_used,
          memory_status: res.memory_status,
        },
      ]);
      const convs = await apiFetch<Array<{ id: string; title: string }>>('/api/copilot/conversations');
      setConversations(convs);
    } finally {
      setSending(false);
    }
  }

  return (
    <div className="grid h-[calc(100vh-5rem)] grid-cols-1 gap-4 lg:grid-cols-4">
      <div className="panel-card flex flex-col space-y-3 overflow-y-auto">
        <div className="flex items-center justify-between">
          <h2 className="text-sm font-semibold text-white">Conversations</h2>
          <button
            onClick={() => { setConversationId(null); setMessages([]); }}
            className="rounded border border-slate-700 px-2 py-0.5 text-[11px] text-sky-300 hover:bg-slate-800"
          >
            + New
          </button>
        </div>
        <div className="text-[11px] text-slate-400">
          Hindsight Memory: <StatusBadge label={memoryStatus} />
        </div>
        <div className="space-y-1">
          {conversations.map((c) => (
            <button
              key={c.id}
              onClick={() => selectConversation(c.id)}
              className={`w-full truncate rounded px-2.5 py-1.5 text-left text-xs ${
                conversationId === c.id ? 'bg-sky-500/15 text-sky-300' : 'text-slate-300 hover:bg-slate-800'
              }`}
            >
              {c.title}
            </button>
          ))}
        </div>
      </div>

      <div className="panel-card flex flex-col lg:col-span-3">
        <div className="mb-3 flex items-center justify-between border-b border-slate-800 pb-2">
          <div>
            <h1 className="text-base font-semibold text-white">Sentinel AI Copilot</h1>
            <p className="text-[11px] text-slate-400">Context-grounded assistant backed by live telemetry, PostgreSQL, and Hindsight memory</p>
          </div>
          <div className="flex gap-1.5">
            {['What incidents are currently active?', 'Show similar historical incidents'].map((q) => (
              <button key={q} onClick={() => setInput(q)} className="rounded border border-slate-700 bg-slate-800/70 px-2 py-1 text-[11px] text-slate-300 hover:bg-slate-800">
                {q}
              </button>
            ))}
          </div>
        </div>

        <div className="flex-1 space-y-3 overflow-y-auto pr-1">
          {messages.length === 0 && (
            <div className="py-12 text-center text-xs text-slate-400">
              Ask about active incidents, service dependencies, metric anomalies, or recovery safety options.
            </div>
          )}
          {messages.map((m, idx) => (
            <div key={idx} className={`rounded-lg p-3 text-xs ${m.role === 'user' ? 'ml-12 bg-sky-900/30 border border-sky-500/30' : 'mr-12 bg-slate-950/80 border border-slate-800'}`}>
              <div className="mb-1 flex items-center justify-between text-[11px] text-slate-400">
                <span className="font-semibold uppercase">{m.role}</span>
                {m.role === 'assistant' && (
                  <span>{m.provider_used || 'deterministic'} • memory: {m.memory_status}</span>
                )}
              </div>
              <div className="whitespace-pre-wrap text-slate-200">{m.content}</div>
            </div>
          ))}
        </div>

        <form onSubmit={sendMessage} className="mt-3 flex gap-2 border-t border-slate-800 pt-3">
          <input
            value={input}
            onChange={(e) => setInput(e.target.value)}
            placeholder="Ask Sentinel Copilot..."
            className="flex-1 rounded border border-slate-700 bg-slate-950 px-3 py-2 text-xs text-white focus:border-sky-500 focus:outline-none"
          />
          <button type="submit" disabled={sending} className="flex items-center gap-1.5 rounded bg-sky-600 px-4 py-2 text-xs font-medium text-white hover:bg-sky-500 disabled:opacity-50">
            <Send className="h-3.5 w-3.5" /> {sending ? 'Thinking...' : 'Send'}
          </button>
        </form>
      </div>
    </div>
  );
}
