import React, { useEffect, useState } from 'react';
import { MessageSquarePlus, RotateCcw, Send, Trash2 } from 'lucide-react';
import { EmptyState } from '../components/EmptyState';
import { StatusBadge } from '../components/StatusBadge';
import { apiFetch } from '../services/api';

interface ChatMsg {
  role: string;
  content: string;
  provider_used?: string | null;
  model_used?: string | null;
  memory_status?: string;
}

interface ConversationSummary {
  id: string;
  title: string;
}

export function CopilotPage() {
  const [conversations, setConversations] = useState<ConversationSummary[]>([]);
  const [conversationId, setConversationId] = useState<string | null>(null);
  const [messages, setMessages] = useState<ChatMsg[]>([]);
  const [input, setInput] = useState('');
  const [lastFailedInput, setLastFailedInput] = useState<string | null>(null);
  const [sending, setSending] = useState(false);
  const [memoryStatus, setMemoryStatus] = useState<string>('unknown');
  const [error, setError] = useState<string | null>(null);
  const [confirmDelete, setConfirmDelete] = useState<ConversationSummary | null>(null);
  const [deletingId, setDeletingId] = useState<string | null>(null);

  async function refreshSidebar() {
    const [convs, mem] = await Promise.all([
      apiFetch<ConversationSummary[]>('/api/copilot/conversations'),
      apiFetch<{ status: string }>('/api/memory/status'),
    ]);
    setConversations(convs);
    setMemoryStatus(mem.status);
  }

  useEffect(() => {
    refreshSidebar().catch((err) => {
      setError(err instanceof Error ? err.message : 'Failed to load conversations');
    });
  }, []);

  async function selectConversation(id: string) {
    setError(null);
    try {
      const data = await apiFetch<{ messages: ChatMsg[] }>(`/api/copilot/conversations/${id}`);
      setConversationId(id);
      setMessages(data.messages);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to load conversation');
    }
  }

  async function handleNewChat() {
    setError(null);
    try {
      const created = await apiFetch<ConversationSummary>('/api/copilot/conversations', {
        method: 'POST',
        body: JSON.stringify({ title: 'New Sentinel Chat' }),
      });
      setConversationId(created.id);
      setMessages([]);
      await refreshSidebar();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to create new chat');
    }
  }

  async function handleConfirmDelete() {
    if (!confirmDelete) return;
    const targetId = confirmDelete.id;
    setDeletingId(targetId);
    setError(null);
    try {
      await apiFetch(`/api/copilot/conversations/${targetId}`, { method: 'DELETE' });
      if (conversationId === targetId) {
        setConversationId(null);
        setMessages([]);
      }
      setConfirmDelete(null);
      await refreshSidebar();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to delete conversation');
    } finally {
      setDeletingId(null);
    }
  }

  async function submitText(text: string) {
    if (!text.trim()) return;
    setError(null);
    setLastFailedInput(null);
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
      await refreshSidebar();
    } catch (err) {
      setLastFailedInput(text);
      setError(err instanceof Error ? err.message : 'Failed to send message');
    } finally {
      setSending(false);
    }
  }

  async function sendMessage(e: React.FormEvent) {
    e.preventDefault();
    if (!input.trim()) return;
    const text = input;
    setInput('');
    await submitText(text);
  }

  return (
    <div className="grid min-h-[calc(100vh-7rem)] grid-cols-1 gap-4 lg:h-[calc(100vh-5rem)] lg:grid-cols-4">
      {/* Conversation History Sidebar */}
      <div className="panel-card flex flex-col space-y-3 overflow-y-auto">
        <div className="flex items-center justify-between">
          <h2 className="text-sm font-semibold text-white">Conversations</h2>
          <button
            onClick={handleNewChat}
            className="flex items-center gap-1 rounded border border-slate-700 px-2 py-1 text-[11px] text-sky-300 hover:bg-slate-800"
          >
            <MessageSquarePlus className="h-3.5 w-3.5" /> New Chat
          </button>
        </div>
        <div className="text-[11px] text-slate-400">
          Hindsight Memory: <StatusBadge label={memoryStatus} />
        </div>

        {conversations.length === 0 ? (
          <EmptyState
            title="No conversations yet"
            description="Start a New Chat or ask Sentinel Copilot a question."
          />
        ) : (
          <div className="space-y-1">
            {conversations.map((c) => (
              <div
                key={c.id}
                className={`flex items-center justify-between gap-1 rounded px-2 py-1.5 text-xs ${
                  conversationId === c.id ? 'bg-sky-500/15 text-sky-300' : 'text-slate-300 hover:bg-slate-800'
                }`}
              >
                <button
                  onClick={() => selectConversation(c.id)}
                  className="flex-1 truncate text-left"
                >
                  {c.title}
                </button>
                <button
                  onClick={() => setConfirmDelete(c)}
                  disabled={deletingId === c.id}
                  aria-label={`Delete ${c.title}`}
                  className="rounded p-1 text-slate-400 hover:bg-rose-500/20 hover:text-rose-300"
                  title="Delete chat"
                >
                  <Trash2 className="h-3.5 w-3.5" />
                </button>
              </div>
            ))}
          </div>
        )}
      </div>

      {/* Main Chat Panel */}
      <div className="panel-card flex flex-col lg:col-span-3">
        <div className="mb-3 flex flex-wrap items-center justify-between gap-2 border-b border-slate-800 pb-2">
          <div>
            <h1 className="text-base font-semibold text-white">Sentinel AI Copilot</h1>
            <p className="text-[11px] text-slate-400">Context-grounded assistant backed by live telemetry, PostgreSQL, and Hindsight memory</p>
          </div>
          <div className="flex flex-wrap gap-1.5">
            {['What incidents are currently active?', 'Show similar historical incidents'].map((q) => (
              <button key={q} onClick={() => setInput(q)} className="rounded border border-slate-700 bg-slate-800/70 px-2 py-1 text-[11px] text-slate-300 hover:bg-slate-800">
                {q}
              </button>
            ))}
          </div>
        </div>

        {error && (
          <div className="mb-3 flex items-center justify-between gap-2 rounded border border-rose-500/40 bg-rose-500/10 px-3 py-2 text-xs text-rose-300">
            <span>{error}</span>
            {lastFailedInput && (
              <button
                onClick={() => submitText(lastFailedInput)}
                className="flex items-center gap-1 rounded bg-rose-600 px-2.5 py-1 text-white hover:bg-rose-500"
              >
                <RotateCcw className="h-3 w-3" /> Retry
              </button>
            )}
          </div>
        )}

        <div className="flex-1 space-y-3 overflow-y-auto pr-1">
          {messages.length === 0 && (
            <div className="py-12 text-center text-xs text-slate-400">
              Ask about active incidents, service dependencies, metric anomalies, or recovery safety options.
            </div>
          )}
          {messages.map((m, idx) => (
            <div
              key={idx}
              className={`rounded-lg p-3 text-xs ${
                m.role === 'user'
                  ? 'ml-auto max-w-[90%] border border-sky-500/30 bg-sky-900/30 sm:max-w-[80%]'
                  : 'mr-auto max-w-[95%] border border-slate-800 bg-slate-950/80 sm:max-w-[85%]'
              }`}
            >
              <div className="mb-1 flex items-center justify-between text-[11px] text-slate-400">
                <span className="font-semibold uppercase">{m.role}</span>
                {m.role === 'assistant' && (
                  <span>
                    {m.provider_used || 'deterministic'} • memory: {m.memory_status}
                  </span>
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
          <button
            type="submit"
            disabled={sending}
            className="flex items-center gap-1.5 rounded bg-sky-600 px-4 py-2 text-xs font-medium text-white hover:bg-sky-500 disabled:opacity-50"
          >
            <Send className="h-3.5 w-3.5" /> {sending ? 'Thinking...' : 'Send'}
          </button>
        </form>
      </div>

      {/* Confirmation Dialog for Delete Chat */}
      {confirmDelete && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 p-4">
          <div className="w-full max-w-sm rounded-lg border border-slate-700 bg-slate-900 p-5 shadow-xl">
            <h3 className="text-sm font-semibold text-white">Delete Conversation?</h3>
            <p className="mt-2 text-xs text-slate-300">
              Permanently delete <span className="font-semibold text-white">"{confirmDelete.title}"</span> and all its messages? This action cannot be undone.
            </p>
            <div className="mt-4 flex justify-end gap-2">
              <button
                onClick={() => setConfirmDelete(null)}
                className="rounded border border-slate-700 px-3 py-1.5 text-xs text-slate-300 hover:bg-slate-800"
              >
                Cancel
              </button>
              <button
                onClick={handleConfirmDelete}
                disabled={deletingId === confirmDelete.id}
                className="rounded bg-rose-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-rose-500 disabled:opacity-50"
              >
                {deletingId === confirmDelete.id ? 'Deleting...' : 'Confirm Delete'}
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
